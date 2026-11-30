"""Loopback chat for captured Mattress Advisor scenarios."""
import asyncio
import re
from contextvars import ContextVar
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from datetime import datetime
from uuid import uuid4
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from agent.graph import build_graph
from agent.bigcommerce_catalog import BigCommerceCatalogError
from agent.prototype_catalog import mark_catalog_matches, product_card_details
from agent.fulfillment_validation import validate_atp_result
from agent.mcp_client import call_atp
from agent.question_lifecycle import is_answered

advisor_progress = ContextVar("advisor_progress", default=lambda stage, **details: None)
conversation_budget = ContextVar("conversation_budget", default=None)

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "agent/prototype_web"
RUN = ROOT / "runs/ra025_live_20261128_cycle5"
SCENARIOS = {
    "firm": ("S02", "A firm queen under $3,000"),
    "base": ("S06", "A queen for my adjustable base"),
    "exclusion": ("S05", "A queen without memory foam"),
}
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}
KNOWLEDGE_IMAGES = {
    name: ROOT / "knowledge/mattress_selection/knowledge_base/images" / name
    for name in ("natural_latex_support.png", "talalay_latex_manufacturing.png",
                 "dunlop_latex_manufacturing.png")
}


CHOICES = {
    "size": (("twin", "Twin", "Simple"), ("twin_xl", "Twin XL", "Simple XL"),
             ("full", "Full", "Double"), ("queen", "Queen", "Grand lit"),
             ("king", "King", "Très grand lit"), ("california_king", "California King", "King californien")),
    "firmness": (("soft", "Soft", "Souple"), ("medium-soft", "Medium-soft", "Mi-souple"),
                 ("medium", "Medium", "Intermédiaire"), ("medium-firm", "Medium-firm", "Moyennement ferme"),
                 ("firm", "Firm", "Ferme"), ("extra-firm", "Extra-firm", "Très ferme")),
}


class Prototype:
    def __init__(self, live_budget=None, cart_writer=None, catalog_details=None, *, per_conversation=False):
        self.sessions = {}
        self.cart_writer = cart_writer
        self.catalog_details = catalog_details
        self.catalog_cache = {}
        self.live_budget = live_budget
        self.per_conversation = per_conversation
        self.metrics = []
        self.recommendation_verdicts = []
        self.live_graph = self.build_live_graph() if live_budget else None
        self.requests = {case["id"]: case["request"] for case in json.loads(
            (ROOT / "docs/baseline_requests.json").read_text())}

    def new_session(self, language):
        if len(self.sessions) >= 24:
            raise ValueError("Restart the local prototype to clear session history.")
        session = uuid4().hex
        self.sessions[session] = {"language": language, "turns": 0}
        if self.live_budget and self.per_conversation:
            from agent.recommendation_runtime import ApiBudget, EvaluationUsage
            self.sessions[session]["budget"] = ApiBudget(
                tpm=self.live_budget.tpm,
                usage=EvaluationUsage(max_cost_usd=self.live_budget.usage.max_cost_usd),
            )
        return session

    def build_live_graph(self):
        from openai import AsyncOpenAI
        from agent.conversation_policy import classify_intent
        from agent.conversational_composer import generate_conversational_response
        from agent.guidance_composer import generate_consultative_guidance
        from agent.knowledge_retrieval import search_knowledge_mcp
        from agent.mcp_client import search_products_mcp
        from agent.question_generator import generate_question
        from agent.recommendation_agent import live
        from agent.requirements_extractor import extract_requirements

        async def structured(schema, messages):
            budget = conversation_budget.get() or self.live_budget
            usage = budget.usage
            output_limit = 2048
            if usage and usage.max_cost_usd <= 0.05:
                output_limit = 256 if usage.max_cost_usd <= 0.015 else 640
            async with AsyncOpenAI(max_retries=0, timeout=45) as client:
                async def parse(**kwargs):
                    kwargs["response_format"] = schema
                    return await client.chat.completions.parse(**kwargs)

                response = await budget.request(parse, {
                    "model": "gpt-4.1-mini", "max_completion_tokens": output_limit, "temperature": 0,
                    "messages": [{"role": {"human": "user", "ai": "assistant"}.get(role, role), "content": content}
                                 for role, content in messages],
                    "response_format": schema.model_json_schema(),
                }, "PROTOTYPE_CONVERSATION", self.metrics)
                parsed = response.choices[0].message.parsed
                if parsed is None:
                    raise ValueError("Structured conversation response unavailable")
                return parsed

        async def extract(message, **context):
            advisor_progress.get()("preferences")
            return await extract_requirements(message, datetime.now(ZoneInfo("America/Chicago")).date(),
                                              structured_call=structured, **context)

        async def classify(message, requirements, **context):
            return await classify_intent(message, requirements, structured_call=structured, **context)

        async def recommend(request):
            result = await live(request, api_budget=conversation_budget.get() or self.live_budget,
                                progress=advisor_progress.get())
            self.metrics.extend(result.get("api_metrics", []))
            self.recommendation_verdicts.append({
                "status": result.get("status"),
                "stages": result.get("stage_status", {}),
                "ranking_mode": result.get("ranking_mode"),
                "comparison_scope": result.get("validated_intermediate_results", {}).get("comparison_scope"),
                "error_type": result.get("error_type"),
                "eligible_candidates": sum(
                    row.get("category") == "TOP_MATCH" for row in result.get("evaluations", [])
                ),
                "validation_errors": [
                    {"phase": event.get("phase"), "iteration": event.get("iteration"),
                     "errors": [str(error)[:1200] for error in event.get("errors", [])[:12]]}
                    for event in result.get("validation_trace", [])[-12:]
                    if event.get("errors")
                ],
                "execution_errors": [
                    {"phase": event.get("phase"), "error_type": event.get("error_type")}
                    for event in result.get("synthesis_errors", [])[-12:]
                ],
            })
            return result

        async def retrieve_education(query, top_k):
            (conversation_budget.get() or self.live_budget).reserve_embedding(query)
            return await asyncio.wait_for(search_knowledge_mcp(query, top_k), timeout=45)

        async def summarize_education(**kwargs):
            return await generate_consultative_guidance(**kwargs, structured_call=structured)

        async def phrase_question(**kwargs):
            if kwargs["target"] in {"size", "postal_code", "budget", "delivery_date", "firmness"}:
                return {"target_attribute": kwargs["target"], "question": kwargs["fallback"]}
            return await generate_question(**kwargs, structured_call=structured)

        async def phrase_reply(plan):
            if plan["decision"] == "ASK_QUESTION":
                if plan["customer_acknowledgment"]:
                    return {"response_text":plan["approved_response"], "question_text":plan["required_question"]}
                return await generate_conversational_response(plan, structured_call=structured)
            # Educational guidance is already phrased and verified by its dedicated composer.
            return {}

        async def search_catalog(size, postal_code, **kwargs):
            advisor_progress.get()("catalog", size=size)
            return await search_products_mcp(size, postal_code, **kwargs)

        return build_graph(extractor_callable=extract, intent_callable=classify, catalog_callable=search_catalog,
                           knowledge_callable=retrieve_education, guidance_callable=summarize_education,
                           question_generator_callable=phrase_question, conversational_callable=phrase_reply,
                           recommendation_callable=recommend, preview_catalog=True, contextual_questions=True,
                           show_tradeoff_alternatives=True, group_shopping_questions=True,
                           contextual_extraction=True)

    async def turn(self, session, message, scenario=None, choice=None):
        entry = self.sessions[session]
        if choice is not None and (
            not isinstance(choice, dict) or choice.get("target") != entry.get("offered_choice")
            or choice.get("value") not in {item[0] for item in CHOICES.get(entry.get("offered_choice"), ())}
        ):
            raise ValueError("Select an offered mattress option.")
        entry.pop("offered_choice", None)
        if entry["turns"] >= 20:
            raise ValueError("Start a new conversation to continue.")
        entry["turns"] += 1
        language = entry["language"]
        if self.live_graph and not scenario:
            token = conversation_budget.set(entry.get("budget"))
            try:
                result = await self.live_graph.ainvoke({"customer_message": message, "reply_language": language,
                                                        "confirmed_choice": choice},
                                                       config={"configurable": {"thread_id": session}})
            except Exception as exc:
                return {"reply": ("Ce tour n’a pas pu être traité." if language == "fr"
                                  else "I couldn’t process this turn. Please try again."),
                        "handoff": True, "diagnostics": {"mode": "live", "error": type(exc).__name__}}
            finally:
                conversation_budget.reset(token)
            turn = self.project_turn(entry, result, "live")
            await self.add_preview_delivery(turn, result.get("requirements", {}).get("postal_code"))
            return turn
        if scenario:
            case_id, _ = SCENARIOS[scenario]
            req = self.requests[case_id]
            preferences = [
                {"description": item["description"], "raw_attribute": item["description"],
                 "constraint_type": "hard" if item["requirement_type"] != "PREFERENCE" else "soft",
                 "source_type": "explicit_preference", "needs_clarification": False,
                 "operator": "not_contains" if item["requirement_type"] == "EXCLUSION" else "eq"}
                for item in req["requirements"]
            ]
            patch = {"size": req["size"], "postal_code": req["postal_code"], "budget": req["budget"],
                     "requested_delivery_date": req["delivery_date"], "preferences": preferences}
            entry["case"] = case_id
        else:
            patch = {}
            entry["case"] = None

        async def extract(_message):
            return patch

        async def empty(*args, **kwargs):
            return {}

        async def classify(*args, **kwargs):
            return {"intent": "BROWSE" if scenario else "DISCOVER"}

        async def question(*args, **kwargs):
            return {}

        async def recommend(request):
            case = entry["case"]
            if not case:
                return {"status": "UNAVAILABLE"}
            recorded = self.requests[case]
            if any(request[key] != recorded[key] for key in ("size", "postal_code", "budget", "delivery_date")):
                return {"status": "UNAVAILABLE"}
            if request["requirements"] != recorded["requirements"]:
                return {"status": "UNAVAILABLE"}
            return json.loads((RUN / f"{case}.json").read_text())

        # Replay extraction is fixture-backed. Free text never selects a captured recommendation.
        graph = build_graph(extractor_callable=extract, intent_callable=classify, catalog_callable=empty,
                            atp_callable=empty, knowledge_callable=empty, guidance_callable=empty,
                            question_generator_callable=question, conversational_callable=empty,
                            recommendation_callable=recommend)
        result = await graph.ainvoke({"customer_message": message, "reply_language": language},
                                     config={"configurable": {"thread_id": session}})
        return self.project_turn(entry, result, "replay")

    def project_turn(self, entry, result, mode):
        from agent.prototype_contract import product_fit_notices, verified_display_matches

        recommendation = result.get("recommendation_result") or {}
        requirements = {item["id"]: item for item in recommendation.get("requirements", [])}
        products = []
        decision = result.get("decision")
        entry.setdefault("options", {})
        brand_choice = result.get("requirements", {}).get("brand_choice")
        preferred_brand = (brand_choice["name"] if brand_choice and brand_choice["mode"] == "PREFER" else None)
        display_matches = verified_display_matches(recommendation, preferred_brand) if mode == "live" else []
        if mode != "live":
            from agent.prototype_contract import validated_options
            if validated_options(recommendation):
                display_matches = recommendation["top_matches"]
        for match in display_matches:
            candidate = match["candidate"]
            sku = candidate["sku"]
            entry["options"][sku] = candidate.get("product_id")
            reasons = [
                {"preference": item["preference"], "reason": item["reason"],
                 "alignment": item.get("alignment"), "sources": item["evidence_refs"]}
                for item in match.get("preference_assessments", [])
                if item.get("preference") and item.get("reason") and item.get("evidence_refs")
            ]
            matched_attributes = list(dict.fromkeys(
                requirements.get(item.get("requirement_id"), {}).get("desired_outcome") or item["preference"]
                for item in match.get("preference_assessments", [])
                if item.get("preference") and item.get("evidence_refs")
                and item.get("knowledge_status") == "KNOWN"
                and item.get("alignment") in {"STRONG", "MODERATE"}
                and item.get("mandatory_satisfied") in {"YES", "NOT_APPLICABLE"}
            ))
            catalog = self.catalog_card(candidate) if mode == "live" else {}
            matched_requirements = [
                requirements[item["requirement_id"]] for item in match.get("preference_assessments", [])
                if item.get("requirement_id") in requirements and item.get("evidence_refs")
                and item.get("knowledge_status") == "KNOWN"
                and item.get("alignment") in {"STRONG", "MODERATE"}
                and item.get("mandatory_satisfied") in {"YES", "NOT_APPLICABLE"}
            ]
            mark_catalog_matches(catalog.get("details", []), matched_requirements)
            products.append({"sku": sku, "name": candidate.get("name") or sku, "price": candidate["price"],
                             "currency": candidate.get("currency") or "USD", **catalog,
                             "delivery": self.card_delivery(sku, match.get("fulfillment") or {}),
                             "fit_notices": product_fit_notices(match.get("preference_assessments", []), requirements),
                             "matched_attributes": matched_attributes if mode != "live" else [],
                             "ranking_rationale": match.get("ranking_rationale") if mode != "live" else None,
                             "reasons": reasons if mode != "live" else [], "can_add": bool(self.cart_writer and entry["options"][sku])})
        turn = project_turn(result, mode)
        if mode == "live":
            targets = [
                target for item in result.get("question_history", [])
                if item.get("turn") == result.get("conversation_turn") and item.get("status") == "ASKED"
                for target in item.get("target_attributes", [])
            ]
            if recommendation.get("status") == "NEEDS_INPUT" and recommendation.get("clarification_topic") == "firmness":
                targets.append("firmness")
            targets = set(targets)
            target = next(iter(targets)) if len(targets) == 1 else None
            if target in CHOICES and not is_answered(result.get("requirements", {}), target):
                entry["offered_choice"] = target
                turn["choice_prompt"] = {"target": target, "options": [
                    {"value": value, "label": french if entry["language"] == "fr" else english}
                    for value, english, french in CHOICES[target]
                ]}
        if result.get("guidance_status") == "GROUNDED":
            cited = {source["chunk_id"] for source in result.get("guidance_sources", [])}
            images = {}
            for chunk in result.get("knowledge_results", []):
                if chunk["chunk_id"] not in cited:
                    continue
                for alt, filename in re.findall(
                    r"!\[([^\]\n]{1,300})\]\(\.\./images/([a-z_]+\.png)\)", chunk["content"]
                ):
                    if filename in KNOWLEDGE_IMAGES and KNOWLEDGE_IMAGES[filename].is_file():
                        images[filename] = {"url": f"/guidance-image/{filename}", "alt": alt}
            turn["guidance_images"] = list(images.values())[:1]
        french = entry["language"] == "fr"
        if products:
            top = products[0]
            matches = [f'{detail["label"]} — {detail["value"]}'
                       for detail in top.get("details", []) if detail.get("matched")]
            if french:
                card_intro = f"J’ai trouvé des options qui respectent vos critères vérifiés. Mon premier choix est {top['name']}."
                if matches:
                    card_intro += " Le catalogue confirme : " + ", ".join(matches) + "."
            else:
                card_intro = f"I found options for you to consider that meet your verified requirements. My top recommendation is {top['name']}."
                if matches:
                    card_intro += " Its catalog matches what you asked for: " + ", ".join(matches) + "."
                else:
                    card_intro += f" It comes in your requested size and is priced at ${float(top['price']):,.2f}."
            if mode == "live":
                top_match = display_matches[0]
                rationale = top_match.get("ranking_rationale") or ""
                findings = [
                    item["reason"] for item in top_match.get("preference_assessments", [])
                    if item.get("reason")
                    and item["reason"].strip().rstrip(".").casefold() not in rationale.casefold()
                    and (
                        item.get("evidence_refs") or item.get("knowledge_status") == "UNKNOWN"
                    )
                ]
                explanation = list(dict.fromkeys(line for line in [rationale, *findings] if line))
                if explanation:
                    card_intro += "\n\n" + " ".join(explanation)
            if french:
                card_intro += " Vous pouvez choisir une option ou me poser d’autres questions."
            else:
                card_intro += " You can add an option to your cart or ask me more about it." if self.cart_writer else " You can ask me more about any option."
            acknowledgment = result.get("customer_acknowledgment") if mode == "live" else None
            turn["reply"] = f"{acknowledgment} {card_intro}" if acknowledgment else card_intro
            medium_firm = any(
                pref.get("attribute") == "firmness" and pref.get("value") == "medium-firm"
                and pref.get("constraint_type") != "hard" and pref.get("operator") == "eq"
                for pref in result.get("requirements", {}).get("preferences", [])
            )
            verified_feels = {
                item.get("reason") for match in display_matches for item in match.get("preference_assessments", [])
                if item.get("verified_finding") == "DOCUMENTED_FIRMNESS"
            }
            if medium_firm and "This mattress has a medium feel." in verified_feels and (
                "This mattress has a medium-firm feel." not in verified_feels
            ):
                turn["reply"] += (
                    " Je n’ai pas pu confirmer de modèle mi-ferme. Si un accueil intermédiaire vous convient aussi, dites-le-moi."
                    if french else " I couldn’t confirm a medium-firm match. If you’re open to a Medium feel, tell me and I’ll check that too."
                )
            if preferred_brand and not french:
                count = sum(row["candidate"].get("brand_name") == preferred_brand for row in display_matches)
                brand = preferred_brand.title()
                note = (f"I included {brand} among the verified matches." if count else
                        f"I couldn’t verify a {brand} match, so I included other brands.")
                turn["reply"] = f"{turn['reply']} {note}"
        turn["products"] = products[:3]
        turn["more_verified_matches"] = products[3:]
        if mode == "live" and products:
            alternatives = []
            assessments_by_sku = {row["candidate"]["sku"]: row.get("preference_assessments", [])
                                  for row in recommendation.get("evaluations", [])}
            for row in recommendation.get("recommended_alternatives", []):
                if not row.get("documented_fit"):
                    continue
                sku = row["candidate"]["sku"]
                product_id = row["candidate"].get("product_id")
                if product_id:
                    entry["options"][sku] = product_id
                alternatives.append({"sku": sku, "name": row["candidate"].get("name") or sku,
                 "price": row["candidate"]["price"], "currency": row["candidate"].get("currency") or "USD",
                 **self.catalog_card(row["candidate"]),
                 "delivery": self.card_delivery(sku, row.get("fulfillment") or {}),
                 "fit_notices": product_fit_notices(assessments_by_sku.get(sku, []), requirements),
                 "tradeoff": row["deviations"][0],
                 "alternative_reason": row["documented_fit"], "criterion": row["criterion"],
                 "comparison_name": row["comparison_name"], "comparison_fit": row["comparison_fit"],
                 "comparison_price": row["comparison_price"],
                 "can_add": bool(self.cart_writer and product_id)})
            turn["alternatives"] = alternatives
        if (mode == "live" and result.get("decision") == "ASK_QUESTION"
                and result.get("selected_question_target") in {"budget", "delivery_date"}
                and result.get("catalog_status") == "RETRIEVED"):
            entry["catalog_page"] = {
                "token": uuid4().hex, "candidates": result.get("candidates", []),
                "postal_code": result.get("requirements", {}).get("postal_code"),
            }
            turn.update(self.catalog_page(entry, entry["catalog_page"]["token"], 0))
        if turn.get("preview_products"):
            preview_intro = ("J’ai trouvé quelques options dans votre taille pour ce code postal. "
                             "Votre budget m’aidera à affiner la sélection." if french else
                             "I found a few options in your size for that ZIP code. "
                             "Your budget will help me narrow them down.")
            if result.get("selected_question_target") == "delivery_date":
                preview_intro = ("J’ai trouvé quelques options dans votre taille pour ce code postal. "
                                 "Votre date de livraison m’aidera à affiner la sélection." if french else
                                 "I found a few options in your size for that ZIP code. "
                                 "Your delivery date will help me narrow them down.")
            acknowledgment = result.get("customer_acknowledgment") or ""
            reply = turn["reply"]
            if acknowledgment and reply.startswith(acknowledgment):
                reply = reply[len(acknowledgment):].lstrip()
                preview_intro = f"{acknowledgment} {preview_intro}"
            turn["reply"] = f"{preview_intro} {reply}"
        if not products and decision == "RECOMMEND" and recommendation.get("status") != "NEEDS_INPUT":
            if recommendation.get("status") == "COMPLETE" and not recommendation.get("top_matches"):
                turn["reply"] += (
                    " On peut revoir votre budget ou votre date de livraison, ou consulter un conseiller en magasin ou par téléphone."
                    if french else " We can revisit your budget or delivery date, or you can speak with a sales associate in store or by phone."
                )
        turn["handoff"] = not products and (result.get("decision") == "RECOMMEND"
                                            or result.get("guidance_status") in {"NO_EVIDENCE", "UNAVAILABLE"})
        return turn

    @staticmethod
    def card_delivery(sku, fulfillment):
        if (fulfillment.get("sku") == sku and fulfillment.get("promise_source") == "SIMULATED_ATP"
                and fulfillment.get("status") in {"AVAILABLE", "LATER_AVAILABLE"}
                and fulfillment.get("earliest_delivery_date")):
            return {"date": fulfillment["earliest_delivery_date"], "simulated": True}
        return None

    def catalog_page(self, entry, token, offset):
        page = entry.get("catalog_page") or {}
        if token is None or token != page.get("token") or type(offset) is not int or offset < 0 or offset % 10:
            raise ValueError("Invalid catalog page.")
        cards = []
        candidates = page["candidates"]
        for candidate in candidates[offset:offset + 10]:
            sku = candidate["sku"]
            product_id = candidate.get("product_id")
            if self.cart_writer and product_id:
                entry["options"][sku] = product_id
            cards.append({"sku": sku, "name": candidate.get("name") or sku, "price": candidate.get("price"),
                          **self.catalog_card(candidate), "can_add": bool(self.cart_writer and product_id)})
        return {"preview_products": cards, "catalog_token": token, "catalog_total": len(candidates),
                "catalog_next_offset": offset + 10 if offset + 10 < len(candidates) else None}

    async def add_preview_delivery(self, turn, postal_code):
        cards = turn.get("preview_products", [])
        if not cards or not postal_code:
            return
        items = [{"sku": sku, "quantity": 1} for sku in dict.fromkeys(card["sku"] for card in cards)]
        # A date is required by ATP. Query from today to retrieve the earliest estimate
        # without assigning a deadline or changing the customer's shopping requirements.
        today = datetime.now(ZoneInfo("America/Chicago")).date().isoformat()
        try:
            advisor_progress.get()("delivery", postal_code=postal_code)
            raw = await asyncio.wait_for(call_atp(items, postal_code, today), timeout=12)
            fulfillment = validate_atp_result(raw, items, today)
        except (RuntimeError, ValueError, OSError, TimeoutError):
            return
        for card in cards:
            card["delivery"] = self.card_delivery(card["sku"], fulfillment[card["sku"]])

    def catalog_card(self, candidate):
        if not self.catalog_details:
            return {"details": []}
        key = candidate.get("product_id"), candidate["sku"]
        if key not in self.catalog_cache:
            try:
                self.catalog_cache[key] = self.catalog_details(*key)
            except (BigCommerceCatalogError, ValueError):
                return {"details": []}
        from copy import deepcopy
        return deepcopy(self.catalog_cache[key])

    def add_to_cart(self, session, sku):
        entry = self.sessions[session]
        product = entry.get("options", {}).get(sku)
        if not product or not self.cart_writer:
            raise ValueError("Select a currently displayed product.")
        cart_id, count = self.cart_writer(product, sku, entry.get("cart"))
        entry["cart"] = cart_id
        return {"count": count}


async def unavailable(*args, **kwargs):
    return {}


async def empty_catalog(size, postal_code, **kwargs):
    return {"source": "BIGCOMMERCE", "size": size, "postal_code": postal_code, "candidates": []}


def project_turn(result, mode):
    recommendation = result.get("recommendation_result") or {}
    return {"reply": result.get("response") or "Please clarify what you are looking for.",
            "education_sources": [
                {key: source.get(key) for key in ("chunk_id", "title", "source_name")}
                for source in result.get("guidance_sources", [])
            ] if result.get("decision") == "PROVIDE_GUIDANCE" else [],
            "diagnostics": {"mode": mode, "decision": result.get("decision"),
                            "knowledge_status": result.get("knowledge_status"),
                            "guidance_status": result.get("guidance_status"),
                            "status": recommendation.get("status"), "stages": recommendation.get("stage_status"),
                            "composer": result.get("composer_status"), "intent": result.get("customer_intent"),
                            "requirements": {key: value for key, value in result.get("requirements", {}).items()
                                             if key in {"size", "budget", "requested_delivery_date"}},
                            "evidence_refs": sorted({ref for match in recommendation.get("top_matches", [])
                                for item in match.get("preference_assessments", []) for ref in item.get("evidence_refs", [])}),
                            "trace": [event.get("event") for event in result.get("trace", [])][-16:]}}


def serve(port, live_log=None, test_cart=False, max_cost_usd=5.0, per_conversation=False):
    from agent.recommendation_runtime import ApiBudget, EvaluationUsage

    from agent.prototype_cart import CartError, add_cart_item, cart_view_url

    app = Prototype(ApiBudget(usage=EvaluationUsage(max_cost_usd=max_cost_usd)) if live_log else None,
                    add_cart_item if test_cart else None, product_card_details if live_log else None,
                    per_conversation=per_conversation)
    runner = asyncio.Runner()

    def save_usage():
        if live_log:
            from dataclasses import asdict
            usage = app.live_budget.usage
            sessions = [entry["budget"].usage for entry in app.sessions.values() if entry.get("budget")]
            totals = asdict(usage)
            if per_conversation:
                for field in ("chat_input", "chat_output", "embedding_input"):
                    totals[field] = sum(getattr(item, field) for item in sessions)
            live_log.write_text(json.dumps({**totals,
                                            "budget_scope": "conversation" if per_conversation else "process",
                                            "estimated_cost_usd": sum(x.estimated_cost for x in sessions)
                                            if per_conversation else usage.estimated_cost,
                                            "conversation_usage": [{**asdict(x), "estimated_cost_usd": x.estimated_cost}
                                                                   for x in sessions],
                                            "estimated_chat_cost_before_cache_usd": sum(
                                                call.get("estimated_chat_cost_before_cache_usd", 0) for call in app.metrics
                                            ),
                                            "api_metrics": app.metrics,
                                            "recommendation_verdicts": app.recommendation_verdicts}, indent=2))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def send_data(self, data, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https://*.bigcommerce.com https://*.bigcommercecdn.com; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/mode":
                self.send_data(json.dumps({"live": bool(live_log)}).encode(), "application/json")
                return
            if self.path in ASSETS:
                name, content_type = ASSETS[self.path]
                self.send_data((WEB / name).read_bytes(), f"{content_type}; charset=utf-8")
            elif self.path.startswith("/guidance-image/"):
                path = KNOWLEDGE_IMAGES.get(self.path.removeprefix("/guidance-image/"))
                if path and path.is_file():
                    self.send_data(path.read_bytes(), "image/png")
                else:
                    self.send_error(404)
            else:
                self.send_error(404)

        def stream_turn(self, session, message, scenario, choice=None):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            disconnected = False

            def emit(record):
                nonlocal disconnected
                if not disconnected:
                    try:
                        self.wfile.write((json.dumps(record) + "\n").encode())
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError):
                        disconnected = True

            async def run_turn():
                token = advisor_progress.set(emit_progress)
                try:
                    return await app.turn(session, message, scenario, choice)
                finally:
                    advisor_progress.reset(token)

            def emit_progress(stage, *, size=None, postal_code=None):
                from agent.catalog_policy import normalize_mattress_size

                record = {"stage": stage}
                if stage == "catalog" and size:
                    record["size"] = normalize_mattress_size(size)
                if stage == "delivery" and isinstance(postal_code, str) and re.fullmatch(r"[0-9]{5}", postal_code):
                    record["postal_code"] = postal_code
                emit(record)

            try:
                result = runner.run(run_turn())
                emit({"result": result})
            except (ValueError, OSError):
                emit({"error": "The advisor could not process this message. Please try again."})
            finally:
                save_usage()

        def do_POST(self):
            origin = self.headers.get("Origin")
            view_cart = self.path == "/cart/view"
            content_type = "application/x-www-form-urlencoded" if view_cart else "application/json"
            if (self.headers.get("Host") not in {f"localhost:{port}", f"127.0.0.1:{port}"}
                    or origin not in {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
                    or self.headers.get_content_type() != content_type):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError
                body = self.rfile.read(size)
                if view_cart:
                    session = parse_qs(body.decode(), max_num_fields=1).get("session", [None])[0]
                    cart_id = app.sessions.get(session, {}).get("cart")
                    if not cart_id or not test_cart:
                        self.send_error(404, "Cart not found")
                        return
                    location = cart_view_url(cart_id)
                    self.send_response(303)
                    self.send_header("Location", location)
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                payload = json.loads(body)
                if self.path == "/session" and payload.get("language") in {"en", "fr"}:
                    result = {"session": app.new_session(payload["language"])}
                elif self.path == "/cart" and payload.get("session") in app.sessions:
                    result = app.add_to_cart(payload["session"], payload["sku"])
                elif self.path == "/catalog/page" and payload.get("session") in app.sessions:
                    entry = app.sessions[payload["session"]]
                    result = app.catalog_page(entry, payload.get("token"), payload.get("offset"))
                    runner.run(app.add_preview_delivery(result, entry["catalog_page"]["postal_code"]))
                elif self.path == "/turn" and payload.get("session") in app.sessions:
                    message = payload["message"]
                    scenario = payload.get("scenario")
                    if not isinstance(message, str) or not 0 < len(message.strip()) <= 1500:
                        raise ValueError
                    if scenario is not None and scenario not in SCENARIOS:
                        raise ValueError
                    if self.headers.get("Accept") == "application/x-ndjson":
                        self.stream_turn(payload["session"], message, scenario, payload.get("choice"))
                        return
                    result = runner.run(app.turn(payload["session"], message, scenario, payload.get("choice")))
                    save_usage()
                else:
                    raise ValueError
            except CartError as exc:
                self.send_data(json.dumps({"error": str(exc)}).encode(), "application/json", 502)
                return
            except OSError:
                self.send_data(b'{"error":"The test store is unavailable."}', "application/json", 502)
                return
            except (ValueError, KeyError, TypeError, AttributeError):
                self.send_data(b'{"error":"Start a new conversation or check your message."}',
                               "application/json", 400)
                return
            self.send_data(json.dumps(result).encode(), "application/json")

    with runner, HTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Mattress Advisor prototype: http://127.0.0.1:{port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--live-log", type=Path, help="Enable one metered live session with a fresh usage file")
    parser.add_argument("--test-cart", action="store_true", help="Use the confirmed BigCommerce test store for cart actions")
    parser.add_argument("--max-cost-usd", type=float, default=5.0, help="Hard reservation limit for the selected budget scope")
    parser.add_argument("--per-conversation", action="store_true", help="Apply the limit independently to each conversation")
    args = parser.parse_args()
    if not 0 < args.max_cost_usd <= 5:
        parser.error("max-cost-usd must be greater than zero and at most $5")
    if args.live_log or args.test_cart:
        import os
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    if args.live_log:
        if (os.getenv("OPENAI_BASE_URL") or os.getenv("RA02_MODEL", "gpt-4o") != "gpt-4o"
                or os.getenv("EMBEDDING_MODEL", "text-embedding-3-small") != "text-embedding-3-small"
                or os.getenv("EXTRACTOR_MODEL", "gpt-4.1-mini") != "gpt-4.1-mini"):
            parser.error("Configured model or API endpoint differs from the approved setup")
        with args.live_log.open("x") as log:
            log.write("{}\n")
    serve(args.port, args.live_log, args.test_cart, args.max_cost_usd, args.per_conversation)
