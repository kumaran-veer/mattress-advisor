"""First LangGraph workflow: assess known candidates, cache ATP, ask next question.

This version intentionally does NOT fabricate catalog candidates or parse free text
into structured requirements. Caller supplies structured requirements/candidates.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from agent.requirements_extractor import extract_requirements
from agent.requirements_state import merge_requirements
from typing import Any
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from agent.state import AdvisorState
from agent.recommendation_evaluator import evaluate_candidates
from agent.provisional_discovery import build_provisional
from agent.decision_shadow_integration import run_shadow_diagnostic
from agent.beam_planner import rank_questions, QUESTIONS
from agent.question_lifecycle import reconcile_needs, reconcile_history, record_question
from agent.mcp_client import call_atp, search_products_mcp
from agent.catalog_discovery import lookup_key, catalog_args, validate_catalog_response
from agent.fulfillment_validation import validate_atp_result, build_fulfillment_summary
from agent.question_generator import generate_question, validate_question
from agent.conversation_policy import classify_intent, fallback_intent, normalize_patch, select_action, resolve_intent
from agent.knowledge_retrieval import search_knowledge_mcp, make_knowledge_query, normalize_knowledge_result
from agent.guidance_composer import (select_evidence, generate_grounded_guidance, validate_guidance,
                                     render_guidance, safe_guidance_fallback, generate_consultative_guidance,
                                     validate_consultative_guidance, render_consultative_guidance)
from agent.conversation_strategy import plan_guidance
from agent.clarification import YES, clarification_plan, discovery_response, customer_facing_question, naturalize_guidance
from agent.conversational_composer import (acknowledge_update, compose_with_fallback,
    generate_conversational_response, with_customer_acknowledgment)


def cache_key(sku: str, zip_code: str, qty: int, date: str) -> str:
    return json.dumps([sku, zip_code, qty, date], separators=(",", ":"))


def build_graph(atp_callable=call_atp, extractor_callable=extract_requirements, *, retailer_timezone="America/Chicago", question_generator_callable=generate_question, intent_callable=classify_intent, knowledge_callable=search_knowledge_mcp, guidance_callable=generate_consultative_guidance, conversational_callable=generate_conversational_response, shadow_enabled=False, shadow_proposer=None, catalog_callable=search_products_mcp, recommendation_callable=None, preview_catalog=False, contextual_questions=False, show_tradeoff_alternatives=False, group_shopping_questions=False, contextual_extraction=False):
    async def extract_and_merge_requirements(state: AdvisorState) -> dict:
        message = state.get("customer_message", "")
        if not message or not message.strip():
            return {"customer_acknowledgment": ""}
        # A bare confirmation belongs to the pending clarification, not requirement extraction.
        pending = state.get("pending_clarification")
        is_confirmation = bool(pending and message.strip().lower().rstrip(".! ") in ("yes", "yeah", "yep", "correct", "exactly", "that\'s right", "that is right", "you got it", "yes please"))
        reference_date = datetime.now(ZoneInfo(retailer_timezone)).date()
        history = state.get("question_history", [])
        previous_question = next((
            item["question"] for item in reversed(history)
            if item.get("turn") == state.get("conversation_turn", 0)
            and item.get("status") == "ASKED" and item.get("question")
        ), None) if contextual_extraction else None
        context = {"previous_question": previous_question} if previous_question else {}
        previous = state.get("requirements", {})
        brand = previous.get("brand_choice") or {}
        last_recommendation = state.get("recommendation_result") or {}
        firmness_answer = (
            last_recommendation.get("status") == "NEEDS_INPUT"
            and last_recommendation.get("clarification_topic") == "firmness"
        ) or any(
            item.get("turn") == state.get("conversation_turn", 0)
            and item.get("status") == "ASKED" and "firmness" in item.get("target_attributes", [])
            for item in history[-1:]
        )
        selection = state.get("confirmed_choice")
        if selection and selection["target"] == "size":
            patch = {"size": selection["value"]}
        elif selection and selection["target"] == "firmness":
            value = selection["value"]
            patch = {"preferences": [{
                "attribute": "firmness", "raw_attribute": "firmness", "value": value,
                "operator": "eq", "source_type": "explicit_preference", "constraint_type": "soft",
                "description": f"Prefers {value} firmness", "evidence": message,
                "needs_clarification": False, "mapping_status": "mapped",
            }]}
        elif (last_recommendation.get("status") == "NO_BRAND_MATCH"
                and brand.get("mode") == "ONLY"
                and brand.get("name") == last_recommendation.get("brand")
                and YES.fullmatch(message)):
            patch = {"brand_choice": None}
        elif is_confirmation:
            patch = {}
        elif extractor_callable is extract_requirements:
            patch = normalize_patch(message, await extractor_callable(message, reference_date=reference_date, **context),
                                    firmness_answer=firmness_answer)
        else:
            patch = normalize_patch(message, await extractor_callable(message, **context),
                                    firmness_answer=firmness_answer)
        merged = merge_requirements(previous, patch, reference_date=reference_date)
        invalidated = bool(merged.pop("atp_results_stale", False))
        # The merger stores an invalidation marker/cache within requirements;
        # the graph owns actual cache/results at the top level.
        merged.pop("atp_cache", None)
        changes = merged != previous
        needs = reconcile_needs(state.get("information_needs"), merged, list(QUESTIONS) + ["postal_code"])
        if merged.get("requested_delivery_date") or merged.get("delivery_window"):
            needs.setdefault("delivery_date", {"asked_count": 0})["status"] = "ANSWERED"
        history = reconcile_history(state.get("question_history", []), merged)
        if needs.get("delivery_date", {}).get("status") == "ANSWERED":
            for item in history:
                if item.get("status") == "ASKED" and item.get("target_attributes") == ["delivery_date"]:
                    item["status"] = "ANSWERED"
        result = {
            "information_needs": needs,
            "question_history": history,
            "conversation_turn": state.get("conversation_turn", 0) + 1,
            "requirements": merged,
            "confirmed_choice": None,
            "customer_acknowledgment": acknowledge_update(
                previous, merged, state.get("reply_language", "en"), message,
            ),
            "requirements_version": state.get("requirements_version", 0) + int(changes),
            "delivery_date_resolution": merged.get("delivery_date_resolution", {}),
            "decision": "",
            "response": "",
            "next_question": None,
            "recommendation_result": None,
            "trace": state.get("trace", []) + [{"event": "requirements_merged", "changed": changes, "atp_invalidated": invalidated}],
        }
        if invalidated:
            result["atp_cache"] = {}
            result["atp_results"] = {}
        return result

    async def discover_catalog(state: AdvisorState) -> dict:
        """Lookup once per size/ZIP/budget combination; never invent catalog results."""
        intent = state.get("customer_intent")
        if intent not in ("DISCOVER", "BROWSE", "COMPARE", "FULFILLMENT") or state.get("clarification_route") == "CLARIFY_REQUEST":
            return {}
        req = state.get("requirements", {})
        if preview_catalog and all(req.get(key) for key in ("requested_delivery_date", "budget")):
            return {}
        key = lookup_key(req)
        if key is None:
            if state.get("catalog_lookup_key") is not None:
                return {"candidates": [], "atp_results": {}, "catalog_lookup_key": None,
                        "catalog_status": "NOT_READY", "catalog_evidence": {}}
            return {}
        brand = req.get("brand_choice")
        if brand:
            key = json.dumps([key, brand])
        if key == state.get("catalog_lookup_key") and state.get("catalog_status") == "RETRIEVED":
            return {"trace": state.get("trace", []) + [{"event": "catalog_cache_hit"}]}
        args = catalog_args(req)
        try:
            raw = await catalog_callable(**args)
            from agent.brand_preferences import filter_brand
            candidates = filter_brand(validate_catalog_response(raw, req), brand)
        except Exception as exc:
            return {"candidates": [], "atp_results": {}, "catalog_lookup_key": key,
                    "catalog_status": "ERROR", "catalog_error": type(exc).__name__,
                    "trace": state.get("trace", []) + [{"event": "catalog_error", "error_type": type(exc).__name__}]}
        return {"candidates": candidates, "atp_results": {}, "catalog_lookup_key": key,
                "catalog_status": "RETRIEVED", "catalog_error": None, "atp_status": "NOT_CHECKED", "fulfillment_summary": {},
                "catalog_evidence": raw.get("product_evidence", {}),
                "catalog_warnings": raw.get("warnings", []),
                "trace": state.get("trace", []) + [{"event": "catalog_retrieved", "count": len(candidates)}]}

    async def assess_fulfillment(state: AdvisorState) -> dict:
        req = state.get("requirements", {})
        candidates = state.get("candidates", [])
        cache = dict(state.get("atp_cache", {}))
        postal = req.get("postal_code")
        date = req.get("requested_delivery_date")
        # Exact-date ATP cannot evaluate flexible windows or unresolved dates.
        # Clear prior results rather than presenting them as current.
        if preview_catalog or not candidates or not postal or not date:
            return {"atp_cache": cache, "atp_results": {}, "fulfillment_summary": {}, "atp_status": "NOT_CHECKED",
                    "trace": state.get("trace", []) + [{"event": "atp_skipped", "reason": "missing candidates, ZIP or date"}]}
        items = [{"sku": c["sku"], "quantity": int(c.get("quantity", 1))} for c in candidates]
        missing = [i for i in items if cache_key(i["sku"], postal, i["quantity"], date) not in cache]
        if missing:
            try:
                response = await atp_callable(missing, postal, date)
                if response.get("status") == "INVALID_REQUEST":
                    return {"atp_cache": cache, "atp_results": {}, "fulfillment_summary": {},
                            "decision": "INVALID_DELIVERY_LOCATION",
                            "response": "I couldn't verify that delivery ZIP code. Could you check it?",
                            "trace": state.get("trace", []) + [{"event": "atp_invalid_request", "reason": response.get("reason_code")}]}
                validated = validate_atp_result(response, missing, date)
            except Exception as exc:
                # Technical errors must never turn into affirmative availability claims.
                return {"atp_results": {}, "fulfillment_summary": {}, "atp_status": "ERROR",
                        "atp_error": type(exc).__name__,
                        "trace": state.get("trace", []) + [{"event": "atp_error", "error_type": type(exc).__name__}]}
            for item in missing:
                key = cache_key(item["sku"], postal, item["quantity"], date)
                cache[key] = {"checked_at": datetime.now(timezone.utc).isoformat(),
                              "result": validated[item["sku"]]}
        results = {i["sku"]: cache[cache_key(i["sku"], postal, i["quantity"], date)]["result"] for i in items}
        return {"atp_cache": cache, "atp_results": results, "atp_status": "VERIFIED",
                "atp_error": None, "fulfillment_summary": build_fulfillment_summary(results),
                "trace": state.get("trace", []) + [{"event": "atp_checked", "requested": len(missing),
                    "cache_hits": len(items)-len(missing), "statuses": {sku: result["status"] for sku, result in results.items()}}]}

    async def recognize_intent(state: AdvisorState) -> dict:
        message = state.get("customer_message", "")
        clarification = clarification_plan(message, state.get("pending_clarification"))
        if clarification["route"] == "CLARIFY_REQUEST":
            return {"customer_intent": "CLARIFY", "clarification_route": "CLARIFY_REQUEST",
                    "pending_clarification": clarification["pending"],
                    "clarification_question": clarification["question"],
                    "intent_source": "clarification_guard",
                    "trace": state.get("trace", []) + [{"event": "request_clarification", "reason": "ambiguous_reference"}]}
        if clarification["route"] == "RECOVER_GUIDANCE":
            return {"customer_intent": "GUIDANCE", "clarification_route": "RECOVER_GUIDANCE",
                    "pending_clarification": None, "resolved_customer_message": clarification["resolved_message"],
                    "intent_source": "clarification_recovery", "recovered_goal": clarification.get("original_goal"),
                    "trace": state.get("trace", []) + [{"event": "clarification_resolved", "resolution": clarification["recovery"]}]}
        cleared = {"pending_clarification": None, "clarification_route": None, "resolved_customer_message": None, "clarification_question": None, "recovered_goal": None}
        recent_question = next((
            item["question"] for item in reversed(state.get("question_history", []))
            if item.get("turn") == state.get("conversation_turn", 0) - 1
            and item.get("status") == "ASKED" and item.get("question")
        ), None) if contextual_questions else None
        try:
            context = {"previous_question": recent_question} if recent_question else {}
            result = await intent_callable(message, state.get("requirements", {}), **context)
            if result.get("intent") not in ("DISCOVER", "GUIDANCE", "BROWSE", "FULFILLMENT", "COMPARE"):
                raise ValueError("Invalid intent")
            source = "llm"
        except Exception:
            result = fallback_intent(message)
            source = "fallback"
        intent, resolution = resolve_intent(message, result["intent"])
        if resolution == "explicit_question_guard":
            source = "explicit_question_guard"
        if intent == "GUIDANCE" and recent_question and result.get("clarifies_last_question"):
            cleared.update(
                clarification_route="EXPLAIN_PREVIOUS_QUESTION",
                resolved_customer_message=(
                    f"Explain this mattress-shopping question in plain language: {recent_question} "
                    f"The customer replied: {message}"
                ),
            )
        return {**cleared, "customer_intent": intent, "intent_source": source,
                "trace": state.get("trace", []) + [{"event": "intent_classified", "intent": intent, "source": source,
                    "original_intent": result["intent"]}]}

    def decide(state: AdvisorState) -> dict:
        if state.get("clarification_route") == "CLARIFY_REQUEST":
            question = state.get("clarification_question")
            return {"decision": "CLARIFY_REQUEST", "response": question, "next_question": question,
                    "selected_question_target": None, "question_kind": "CLARIFICATION",
                    "trace": state.get("trace", []) + [{"event": "action_selected", "decision": "CLARIFY_REQUEST"}]}
        if state.get("decision") == "INVALID_DELIVERY_LOCATION":
            return {}
        ranked = rank_questions(state.get("requirements", {}), information_needs=state.get("information_needs", {}))
        result = select_action(message=state.get("customer_message", ""),
            intent=state.get("customer_intent", "DISCOVER"), requirements=state.get("requirements", {}),
            candidates=state.get("candidates", []), atp_results=state.get("atp_results", {}),
            information_needs=state.get("information_needs", {}), ranked=ranked)
        req = state.get("requirements", {})
        shopping = state.get("customer_intent") in {"DISCOVER", "BROWSE", "COMPARE", "FULFILLMENT"}
        if preview_catalog and shopping and result["decision"] not in {"CLARIFY_REQUEST", "NEED_DELIVERY_CLARIFICATION"}:
            french = state.get("reply_language") == "fr"
            questions = {
                "size": ("Quelle taille de matelas recherchez-vous ?" if french else "What mattress size are you looking for?"),
                "postal_code": ("Quel code postal dois-je utiliser pour la livraison ?" if french else "Which five-digit ZIP code should I use for delivery?"),
                "budget": ("Quel est votre budget maximum ?" if french else "What’s your maximum budget for the mattress?"),
                "delivery_date": ("À quelle date souhaitez-vous la livraison ?" if french else "What date would you like delivery by?"),
            }
            missing = next((target for target in questions if not req.get(
                "requested_delivery_date" if target == "delivery_date" else target
            )), None)
            if missing:
                result = {"decision": "ASK_QUESTION", "selected_question_target": missing,
                          "question_kind": "CLARIFICATION", "question_fallback": questions[missing]}
                if group_shopping_questions:
                    if missing == "size" and not req.get("postal_code"):
                        result.update(grouped_question_targets=["size", "postal_code"], question_fallback=(
                            "Quelle taille recherchez-vous et quel est votre code postal de livraison ?" if french
                            else "What mattress size do you need, and what’s your five-digit delivery ZIP code? Reply with both, like King and 77479."
                        ))
                    elif missing == "budget" and not req.get("requested_delivery_date"):
                        result.update(grouped_question_targets=["budget", "delivery_date"], question_fallback=(
                            "Quel est votre budget maximum et pour quelle date souhaitez-vous la livraison ?" if french
                            else "What’s your maximum budget, and when would you like the mattress delivered?"
                        ))
            else:
                result = {"decision": "RECOMMEND"}
        elif (recommendation_callable and shopping
                and result["decision"] in {"SHOW_PROVISIONAL", "NEED_CATALOG"}
                and all(req.get(key) for key in ("size", "postal_code", "requested_delivery_date", "budget"))):
            result = {"decision": "RECOMMEND"}
        elif (recommendation_callable and (result["decision"] == "NEED_CATALOG"
                                            or state.get("customer_intent") == "FULFILLMENT"
                                            and result["decision"] == "ASK_QUESTION")
              and req.get("size") and req.get("postal_code")
              and not all(req.get(key) for key in ("requested_delivery_date", "budget"))):
            target = "delivery_date" if not req.get("requested_delivery_date") else "budget"
            french = state.get("reply_language") == "fr"
            questions = {
                "delivery_date": ("À quelle date souhaitez-vous la livraison ?" if french
                                  else "What date would you like delivery by?"),
                "budget": ("Quel est votre budget maximum ?" if french else "What is your maximum budget?"),
            }
            result = {"decision": "ASK_QUESTION", "selected_question_target": target,
                      "question_kind": "CLARIFICATION", "question_fallback": questions[target]}
        result.setdefault("next_question", None)
        result.setdefault("grouped_question_targets", [])
        result["selected_question_target"] = result.get("selected_question_target")
        result["question_kind"] = result.get("question_kind")
        result["question_fallback"] = result.get("question_fallback")
        result["trace"] = state.get("trace", []) + [{"event": "action_selected",
            "intent": state.get("customer_intent"), "decision": result["decision"],
            "selected_target": result.get("selected_question_target"), "ranked": ranked}]
        return result

    def prepare_recommendation_evidence(state: AdvisorState) -> dict:
        """Read-only eligibility preparation; cannot change Decision Agent's action."""
        result = evaluate_candidates(state.get('candidates', []), state.get('atp_results', {}),
                                     state.get('requirements', {}), atp_status=state.get('atp_status', 'NOT_CHECKED'))
        return {'recommendation_evidence': result,
                'trace': state.get('trace', []) + [{'event':'recommendation_eligibility_prepared',
                    'eligible_count':len(result['eligible_skus']), 'suitability_assessed':False}]}

    async def evaluate_shadow_decision(state: AdvisorState) -> dict:
        # Diagnostic-only; never changes authoritative workflow fields.
        return await run_shadow_diagnostic(
            state, enabled=shadow_enabled, proposer=shadow_proposer,
        )

    async def retrieve_guidance_knowledge(state: AdvisorState) -> dict:
        """D.1 only: retrieve evidence; do not generate advice or invent product claims."""
        if state.get('decision') != 'PROVIDE_GUIDANCE':
            return {'knowledge_results': [], 'knowledge_query': None, 'knowledge_status': 'NOT_REQUIRED'}
        explaining_question = state.get("clarification_route") == "EXPLAIN_PREVIOUS_QUESTION"
        query = make_knowledge_query(
            state.get("resolved_customer_message") or state.get("customer_message", ""),
            {} if explaining_question else state.get("requirements", {}),
        )
        try:
            limit = 8 if contextual_questions else 4
            raw = await knowledge_callable(query, limit)
            results = normalize_knowledge_result(raw, max_results=limit)
            status = 'RETRIEVED' if results else 'NO_EVIDENCE'
        except Exception as exc:
            results = []
            status = 'ERROR'
            error_type = type(exc).__name__
        event = {'event': 'knowledge_retrieval', 'status': status, 'count': len(results),
                 'source_ids': [r['chunk_id'] for r in results]}
        if status == 'ERROR':
            event['error_type'] = error_type
        return {'knowledge_query': query, 'knowledge_results': results,
                'knowledge_status': status, 'trace': state.get('trace', []) + [event]}

    async def compose_guidance(state: AdvisorState) -> dict:
        if state.get('decision') != 'PROVIDE_GUIDANCE':
            return {'guidance_sources': [], 'guidance_status': 'NOT_REQUIRED', 'conversation_strategy': None}
        guidance_message = state.get('resolved_customer_message') or state.get('customer_message', '')
        strategy = plan_guidance(guidance_message, state.get('requirements', {}),
                                 state.get('information_needs', {}))
        # The confirmation resolves a shopping feature, not a request for a glossary entry.
        # Preserve the shopping goal and ask the highest-ranked missing requirement.
        if state.get("clarification_route") == "EXPLAIN_PREVIOUS_QUESTION":
            strategy.update(goal="EXPLAIN_PREVIOUS_QUESTION", question_target=None,
                            question_fallback=None, max_questions=0)
        elif state.get('recovered_goal') == 'FIND_MATTRESS':
            strategy = dict(strategy)
            ranked = rank_questions(state.get('requirements', {}),
                                    information_needs=state.get('information_needs', {}))
            if ranked:
                strategy.update(goal='EXPLAIN_AND_DISCOVER', question_target=ranked[0]['slot'],
                                question_fallback=ranked[0]['question'], max_questions=1)
            else:
                strategy.update(goal='EXPLAIN_ONLY', question_target=None,
                                question_fallback=None, max_questions=0)
        status = state.get('knowledge_status', 'NO_EVIDENCE')
        retrieved = state.get('knowledge_results', [])
        # The live composer can assess semantic results for a multi-topic inquiry.
        # The legacy topic filter covers only motion, pressure and cooling.
        evidence = retrieved[:4] if contextual_questions else select_evidence(guidance_message, retrieved)
        def continue_without_guidance(failure_status):
            fallback = safe_guidance_fallback(failure_status)
            if not contextual_questions or explaining_question:
                return fallback, None
            ranked = rank_questions(state.get('requirements', {}),
                                    information_needs=state.get('information_needs', {}))
            question = strategy.get('question_fallback') or (ranked[0]['question'] if ranked else None)
            return "I couldn’t verify that detail just yet." + (f" {question}" if question else ""), question

        if not evidence:
            response, question = continue_without_guidance(status)
            return {'response': response, 'guidance_status': 'NO_EVIDENCE', 'next_question': question,
                    'guidance_sources': [], 'conversation_strategy': strategy,
                    'trace': state.get('trace', []) + [{'event': 'guidance_composed', 'status': 'NO_EVIDENCE', 'source_ids': []}]}
        try:
            draft = await guidance_callable(message=guidance_message,
                                            requirements=state.get('requirements', {}),
                                            evidence=evidence, strategy=strategy)
            # Backward compatibility for injected D.2 composer test doubles.
            if 'claims' in draft:
                valid, reason = validate_guidance(draft, evidence)
                if not valid:
                    raise ValueError(reason)
                response, sources = render_guidance(draft, evidence)
                response = naturalize_guidance(response)
                question = None
                needs, history = state.get('information_needs', {}), state.get('question_history', [])
            else:
                valid, reason = validate_consultative_guidance(draft, evidence)
                if not valid:
                    raise ValueError(reason)
                question = None
                target = strategy.get('question_target')
                fallback = strategy.get('question_fallback')
                source = 'none'
                if target and fallback:
                    question, source = fallback, 'fallback'
                    try:
                        generated = await question_generator_callable(
                            target=target, fallback=fallback, requirements=state.get('requirements', {}),
                            question_history=state.get('question_history', []), kind='DISCOVERY')
                        qvalid, _ = validate_question(generated, target)
                        if qvalid:
                            question, source = generated['question'], 'llm'
                    except Exception:
                        pass
                    needs, history = record_question(
                        state.get('information_needs', {}), state.get('question_history', []),
                        question=question, targets=[target], turn=state.get('conversation_turn', 0),
                        kind='DISCOVERY')
                    if history and history[-1].get('turn') == state.get('conversation_turn', 0):
                        history[-1]['generation_source'] = source
                        history[-1]['strategy_version'] = 'phase-d3'
                else:
                    needs, history = state.get('information_needs', {}), state.get('question_history', [])
                response, sources = render_consultative_guidance(draft, evidence, question)
                response = naturalize_guidance(response)
            outcome = 'GROUNDED'
        except Exception as exc:
            response, question = continue_without_guidance('ERROR')
            sources = []
            needs, history = state.get('information_needs', {}), state.get('question_history', [])
            outcome = 'FALLBACK'
            reason = type(exc).__name__
        event = {'event': 'guidance_composed', 'status': outcome,
                 'source_ids': [s['chunk_id'] for s in sources],
                 'question_target': strategy.get('question_target') if question else None}
        if outcome == 'FALLBACK':
            event['reason'] = reason
        return {'response': response, 'guidance_status': outcome, 'guidance_sources': sources,
                'conversation_strategy': strategy, 'next_question': question,
                'information_needs': needs, 'question_history': history,
                'trace': state.get('trace', []) + [event]}

    async def formulate_and_record_question(state: AdvisorState) -> dict:
        if state.get("decision") != "ASK_QUESTION":
            return {}
        target = state.get("selected_question_target")
        fallback = state.get("question_fallback")
        if not target or not fallback:
            raise ValueError("ASK_QUESTION requires a target and fallback")
        question = fallback
        source = "fallback"
        reason = None
        targets = state.get("grouped_question_targets") or [target]
        if len(targets) == 1:
            try:
                generated = await question_generator_callable(
                    target=target, fallback=fallback,
                    requirements=state.get("requirements", {}),
                    question_history=state.get("question_history", []),
                    kind=state.get("question_kind", "DISCOVERY"),
                )
                valid, reason = validate_question(generated, target)
                if valid:
                    question = generated["question"]
                    source = "llm"
            except Exception as exc:
                reason = f"generation_failed:{type(exc).__name__}"
        if state.get("question_kind", "DISCOVERY") == "DISCOVERY":
            question = customer_facing_question(question, target, state.get("customer_message", ""))
        needs, history = record_question(
            state.get("information_needs", {}), state.get("question_history", []),
            question=question, targets=targets, turn=state.get("conversation_turn", 0),
            kind=state.get("question_kind", "DISCOVERY"),
        )
        # Preserve Phase B's history shape, adding non-breaking provenance metadata.
        if history and history[-1].get("turn") == state.get("conversation_turn", 0):
            history[-1]["generation_source"] = source
            history[-1]["strategy_version"] = "phase-c-v1"
        response = discovery_response(question, target, state.get("customer_message", "")) if state.get("question_kind", "DISCOVERY") == "DISCOVERY" else question
        return {"next_question": question, "response": response,
                "information_needs": needs, "question_history": history,
                "trace": state.get("trace", []) + [{"event": "question_generated",
                    "target": target, "source": source, "fallback_reason": reason}]}

    def prepare_provisional_response(state: AdvisorState) -> dict:
        return build_provisional(state)

    async def recommend(state: AdvisorState) -> dict:
        from agent.prototype_contract import recommendation_request
        request = recommendation_request(state["requirements"], state.get("reply_language", "en"))
        if request is None:
            unresolved = next((p for p in state["requirements"].get("preferences", [])
                               if p.get("needs_clarification") or not p.get("description")), {})
            label = unresolved.get("attribute") or unresolved.get("raw_attribute") or ""
            return {"recommendation_result": {"status": "NEEDS_INPUT",
                                              "clarification_topic": str(label).replace("_", " ")[:100]}}
        if show_tradeoff_alternatives:
            request.update(budget_flexible=True, delivery_flexible=True, show_tradeoff_alternatives=True)
        try:
            return {"recommendation_result": await recommendation_callable(request)}
        except Exception as exc:
            return {"recommendation_result": {"status": "UNAVAILABLE", "error_type": type(exc).__name__}}

    async def compose_conversational_response(state: AdvisorState) -> dict:
        result = await compose_with_fallback(state, conversational_callable)
        event = {'event': 'conversational_composer', 'status': result['composer_status']}
        if result.get('composer_reason'):
            event['reason'] = result['composer_reason']
        result['trace'] = state.get('trace', []) + [event]
        return with_customer_acknowledgment(state, result)

    builder = StateGraph(AdvisorState)
    builder.add_node("extract_and_merge_requirements", extract_and_merge_requirements)
    builder.add_node("discover_catalog", discover_catalog)
    builder.add_node("assess_fulfillment", assess_fulfillment)
    builder.add_node("recognize_intent", recognize_intent)
    builder.add_node("decide", decide)
    builder.add_node("prepare_recommendation_evidence", prepare_recommendation_evidence)
    builder.add_node("evaluate_shadow_decision", evaluate_shadow_decision)
    builder.add_node("formulate_and_record_question", formulate_and_record_question)
    builder.add_node("retrieve_guidance_knowledge", retrieve_guidance_knowledge)
    builder.add_node("compose_guidance", compose_guidance)
    builder.add_node("compose_conversational_response", compose_conversational_response)
    builder.add_node("prepare_provisional_response", prepare_provisional_response)
    builder.add_node("recommend", recommend)
    builder.add_edge(START, "extract_and_merge_requirements")
    builder.add_edge("extract_and_merge_requirements", "recognize_intent")
    builder.add_edge("recognize_intent", "discover_catalog")
    builder.add_edge("discover_catalog", "assess_fulfillment")
    builder.add_edge("assess_fulfillment", "decide")
    builder.add_conditional_edges("decide", lambda state: (
        "recommend" if state.get("decision") == "RECOMMEND" else "prepare_recommendation_evidence"
    ), ["recommend", "prepare_recommendation_evidence"])
    builder.add_edge("recommend", "compose_conversational_response")
    builder.add_edge("prepare_recommendation_evidence", "evaluate_shadow_decision")
    builder.add_edge("evaluate_shadow_decision", "retrieve_guidance_knowledge")
    builder.add_edge("retrieve_guidance_knowledge", "compose_guidance")
    builder.add_edge("compose_guidance", "formulate_and_record_question")
    builder.add_edge("formulate_and_record_question", "prepare_provisional_response")
    builder.add_edge("prepare_provisional_response", "compose_conversational_response")
    builder.add_edge("compose_conversational_response", END)
    return builder.compile(checkpointer=InMemorySaver())
