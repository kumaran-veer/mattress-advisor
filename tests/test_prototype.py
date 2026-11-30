import unittest
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agent.graph import build_graph
from agent.conversation_policy import normalize_patch, resolve_intent
from agent.prototype import Prototype, conversation_budget, empty_catalog, unavailable
from agent.conversational_composer import acknowledge_update, with_customer_acknowledgment
from agent.prototype_contract import product_fit_notices, render_recommendation
from agent.prototype_cart import CartError, add_cart_item
from agent.recommendation_runtime import ApiBudget, EvaluationUsage


class PrototypeTests(unittest.IsolatedAsyncioTestCase):
    async def test_grouped_size_and_zip_question_uses_one_text_reply(self):
        extract = AsyncMock(return_value={})
        graph = build_graph(extractor_callable=extract, intent_callable=AsyncMock(return_value={"intent": "DISCOVER"}),
                            catalog_callable=empty_catalog, question_generator_callable=unavailable,
                            conversational_callable=unavailable, preview_catalog=True, group_shopping_questions=True)
        app = Prototype()
        app.live_graph = graph
        session = app.new_session("en")
        turn = await app.turn(session, "Help me find a mattress")
        self.assertIn("Reply with both, like King and 77479", turn["reply"])
        self.assertNotIn("choice_prompt", turn)
        turn = await app.turn(session, "King and 77479")
        self.assertEqual(turn["diagnostics"]["requirements"]["size"], "king")

    def test_card_fit_notices_distinguish_uncertainty_and_documented_mismatch(self):
        findings = [
            {"requirement_id": "sleep", "knowledge_status": "UNKNOWN", "alignment": "UNKNOWN"},
            {"requirement_id": "firmness", "knowledge_status": "KNOWN", "alignment": "CONTRARY",
             "reason": "This mattress has a medium feel."},
            {"requirement_id": "supported", "knowledge_status": "KNOWN", "alignment": "STRONG"},
        ]
        requirements = {key: {"desired_outcome": label} for key, label in [
            ("sleep", "Side-sleeper fit"), ("firmness", "Firm feel"), ("supported", "Adjustable base"),
        ]}
        self.assertEqual(product_fit_notices(findings, requirements), [
            {"kind": "unverified", "label": "Side-sleeper fit", "detail": None},
            {"kind": "mismatch", "label": "Firm feel", "detail": "This mattress has a medium feel."},
        ])

    async def test_short_firmness_answer_replaces_unresolved_extraction(self):
        extractor = AsyncMock(return_value={"preferences": [
            {"attribute": "firmness", "description": "Something firm", "needs_clarification": True},
        ]})
        graph = build_graph(extractor_callable=extractor, intent_callable=AsyncMock(return_value={"intent": "DISCOVER"}),
                            catalog_callable=empty_catalog, question_generator_callable=unavailable,
                            conversational_callable=unavailable, preview_catalog=True)
        config = {"configurable": {"thread_id": "short-firmness-reply"}}
        await graph.aupdate_state(config, {"conversation_turn": 1, "question_history": [{
            "turn": 1, "status": "ASKED", "question": "What feel do you prefer?",
            "target_attributes": ["firmness"],
        }]})
        result = await graph.ainvoke({"customer_message": "something firm"}, config)
        preference = result["requirements"]["preferences"][0]
        self.assertEqual(preference["value"], "firm")
        self.assertFalse(preference["needs_clarification"])
        self.assertIn("firmer feel", result["customer_acknowledgment"])
        self.assertEqual(normalize_patch("something firm", {})["preferences"], [])
        self.assertEqual(normalize_patch("something firmer", {}, firmness_answer=True)["preferences"], [])

    async def test_choice_is_offered_only_for_unanswered_target_and_applied_without_extraction(self):
        extractor = AsyncMock(return_value={})
        graph = build_graph(extractor_callable=extractor, intent_callable=AsyncMock(return_value={"intent": "DISCOVER"}),
                            catalog_callable=empty_catalog, question_generator_callable=unavailable,
                            conversational_callable=unavailable, preview_catalog=True)
        app = Prototype()
        app.live_graph = graph
        session = app.new_session("en")
        turn = await app.turn(session, "Help me find a mattress")
        self.assertEqual(turn["choice_prompt"]["target"], "size")
        choice = {"target": "size", "value": "queen"}
        turn = await app.turn(session, "Queen", choice=choice)
        self.assertEqual(turn["diagnostics"]["requirements"]["size"], "queen")
        self.assertNotIn("choice_prompt", turn)
        extractor.assert_awaited_once()
        with self.assertRaises(ValueError):
            await app.turn(session, "King", choice={"target": "size", "value": "king"})

    async def test_live_conversations_have_independent_spending_guards(self):
        budgets = []

        async def invoke(*args, **kwargs):
            budget = conversation_budget.get()
            budgets.append(budget)
            if not budget.usage.stopped:
                budget.usage.reserve(chat_input=100)
            return {"response": "OK"}

        graph = SimpleNamespace(ainvoke=invoke)
        with patch.object(Prototype, "build_live_graph", return_value=graph):
            app = Prototype(ApiBudget(usage=EvaluationUsage(max_cost_usd=2.50)), per_conversation=True)
        first, second = app.new_session("en"), app.new_session("en")
        await app.turn(first, "one")
        app.sessions[first]["budget"].usage.stopped = True
        await app.turn(first, "two")
        await app.turn(second, "three")
        self.assertIs(budgets[0], budgets[1])
        self.assertIsNot(budgets[0], budgets[2])
        self.assertEqual([b.usage.max_cost_usd for b in budgets], [2.50] * 3)
        self.assertFalse(budgets[2].usage.stopped)
        self.assertIsNone(conversation_budget.get())

    def test_catalog_pages_ten_at_a_time_and_binds_the_session_snapshot(self):
        app = Prototype()
        entry = app.sessions[app.new_session("en")]
        first = app.project_turn(entry, {
            "decision": "ASK_QUESTION", "selected_question_target": "budget",
            "catalog_status": "RETRIEVED", "requirements": {"postal_code": "77479"},
            "candidates": [{"sku": str(i), "price": 1000} for i in range(23)],
        }, "live")
        token = first["catalog_token"]
        second = app.catalog_page(entry, token, first["catalog_next_offset"])
        third = app.catalog_page(entry, token, second["catalog_next_offset"])
        self.assertEqual([len(p["preview_products"]) for p in (first, second, third)], [10, 10, 3])
        self.assertEqual([p["preview_products"][0]["sku"] for p in (first, second, third)], ["0", "10", "20"])
        self.assertIsNone(third["catalog_next_offset"])
        with self.assertRaises(ValueError):
            app.catalog_page({}, token, 10)
        self.assertEqual({k: v for k, v in normalize_patch("King and 77479", {}).items() if v},
                         {"size": "king", "postal_code": "77479"})
        self.assertNotIn("size", normalize_patch("King Street and 77479", {}))

    async def test_brand_only_filters_catalog_preview_and_survives_later_turns(self):
        from agent.brand_preferences import filter_brand
        rows = [{"sku": "serta", "size": "queen", "brand_name": "SERTA"},
                {"sku": "other", "size": "queen", "brand_name": "HUSH"}]
        self.assertEqual(filter_brand(rows, {"name": "SERTA", "mode": "ONLY"}), rows[:1])
        self.assertEqual(filter_brand(rows, {"name": "SERTA", "mode": "PREFER"}), rows)
        extract = AsyncMock(side_effect=[
            {"size": "queen", "postal_code": "77479", "brand_choice": {"name": "SERTA", "mode": "ONLY"}},
            {"budget": 2500, "requested_delivery_date": "2099-12-13"},
        ])
        recommend = AsyncMock(return_value={"status": "NO_BRAND_MATCH", "brand": "SERTA"})
        graph = build_graph(extractor_callable=extract, intent_callable=AsyncMock(return_value={"intent": "DISCOVER"}),
                            catalog_callable=AsyncMock(return_value={"size": "queen", "postal_code": "77479",
                                                                     "candidates": rows}),
                            recommendation_callable=recommend, preview_catalog=True,
                            question_generator_callable=unavailable, conversational_callable=unavailable)
        config = {"configurable": {"thread_id": "brand-only"}}
        result = await graph.ainvoke({"customer_message": "Serta only, queen, ZIP 77479"}, config)
        self.assertEqual(result["candidates"], [{**rows[0], "quantity": 1}])
        result = await graph.ainvoke({"customer_message": "2500, deliver by December 13"}, config)
        self.assertEqual(recommend.await_args.args[0]["brand_choice"], {"name": "SERTA", "mode": "ONLY"})
        self.assertIn("Would you like me to check other brands?", result["response"])
        prior_request = recommend.await_args.args[0]
        extract.side_effect = None
        extract.return_value = {}
        result = await graph.ainvoke({"customer_message": "No"}, config)
        self.assertEqual(recommend.await_args.args[0], prior_request)
        await graph.ainvoke({"customer_message": "Yes"}, config)
        widened_request = recommend.await_args.args[0]
        self.assertEqual(widened_request, {key: value for key, value in prior_request.items() if key != "brand_choice"})

    async def test_medium_firm_survives_partial_zip_and_budget_turns(self):
        messages = {
            "I like medium firm": {"preferences": [{"attribute": "firmness",
                "description": "Prefers medium firm", "needs_clarification": True}]},
            "King and 7747": {"size": "king"},
            "77479": {"postal_code": "77479"},
            "3700 and delivered in 2 weeks": {"budget": 3700, "requested_delivery_date": "2099-12-13"},
        }
        extract = AsyncMock(side_effect=lambda message: messages[message])
        recommend = AsyncMock(return_value={"status": "COMPLETE"})
        graph = build_graph(extractor_callable=extract, intent_callable=AsyncMock(return_value={"intent": "DISCOVER"}),
                            catalog_callable=empty_catalog, recommendation_callable=recommend, preview_catalog=True,
                            question_generator_callable=unavailable, conversational_callable=unavailable)
        config = {"configurable": {"thread_id": "medium-firm-replay"}}
        for message in messages:
            result = await graph.ainvoke({"customer_message": message}, config)
        self.assertEqual(result["requirements"]["preferences"][0]["value"], "medium-firm")
        recommend.assert_awaited_once()
        self.assertEqual(recommend.await_args.args[0]["requirements"][0]["description"],
                         "Prefers medium-firm firmness")
        self.assertEqual(normalize_patch("I prefer a medium feel", {})["preferences"][0]["value"], "medium")
        self.assertFalse(normalize_patch("I don't like medium firm", {})["preferences"])

    def test_brand_variety_preserves_verified_fit_and_additional_matches(self):
        def match(sku, brand, price=1000, alignment="STRONG"):
            return {"candidate": {"sku": sku, "brand_id": brand, "price": price, "currency": "USD"},
                    "category": "TOP_MATCH", "preference_assessments": [{
                        "requirement_id": "R1", "knowledge_status": "KNOWN", "alignment": alignment,
                    }]}

        rows = [match("A", 1), match("B", 1), match("C", 2), match("D", 3, 1100)]
        result = {"status": "COMPLETE", "ranking_mode": "LLM", "top_matches": rows[:3],
                  "stage_status": dict.fromkeys(("ASSESSMENT", "COMPARISON", "RANKING"), "PASS"),
                  "ranking_metadata": {row["candidate"]["sku"]: {"rank": i}
                                       for i, row in enumerate(rows, 1)},
                  "evaluations": rows + [match("Unranked", 4)],
                  "validated_intermediate_results": {"comparisons": [
                      {"sku": "B", "comparison_sku": "C", "preference_comparisons": [
                          {"relative_alignment": "COMPARABLE"},
                      ]},
                  ]}}
        app = Prototype()
        entry = app.sessions[app.new_session("en")]
        state = {"decision": "RECOMMEND", "recommendation_result": result}
        turn = app.project_turn(entry, state, "live")
        self.assertEqual([p["sku"] for p in turn["products"]], ["A", "C", "B"])
        self.assertEqual([p["sku"] for p in turn["more_verified_matches"]], ["D"])
        self.assertEqual(turn["alternatives"], [])
        rows[2]["preference_assessments"][0]["alignment"] = "CONTRARY"
        turn = app.project_turn(entry, state, "live")
        self.assertEqual([p["sku"] for p in turn["products"]], ["A", "B", "C"])

    def test_recommendation_failure_explains_the_failed_stage(self):
        reply = render_recommendation({"status": "PARTIAL", "stage_status": {
            "ASSESSMENT": "PASS", "COMPARISON": "FAILED",
        }}, "en")
        self.assertIn("found options", reply)
        self.assertIn("try the comparison again", reply)
        capped_reply = render_recommendation({
            "status": "PARTIAL", "stage_status": {"ASSESSMENT": "FAILED"},
            "synthesis_errors": [{"phase": "ASSESSMENT", "error_type": "EvaluationLimitReached"}],
        }, "en")
        self.assertIn("preview reached its usage limit", capped_reply)

    def test_material_advice_routes_to_guidance_and_only_uses_cited_local_images(self):
        intent, _ = resolve_intent("I like a firm mattress. Should I buy a latex mattress", "DISCOVER")
        self.assertEqual(intent, "GUIDANCE")
        app = Prototype()
        result = app.project_turn(app.sessions[app.new_session("en")], {
            "decision": "PROVIDE_GUIDANCE",
            "guidance_status": "GROUNDED",
            "guidance_sources": [{"chunk_id": "cited"}],
            "knowledge_results": [
                {"chunk_id": "cited", "content": (
                    "![Latex support diagram](../images/natural_latex_support.png) "
                    "![Remote tracking image](https://example.com/tracking.png)"
                )},
                {"chunk_id": "uncited", "content":
                    "![Latex manufacturing](../images/talalay_latex_manufacturing.png)"},
            ],
        }, "live")
        self.assertEqual(result["guidance_images"], [{
            "url": "/guidance-image/natural_latex_support.png", "alt": "Latex support diagram",
        }])

    def test_verified_tradeoff_cards_use_their_own_cart_variants(self):
        cart = unittest.mock.Mock(side_effect=[("test-cart", 1), ("test-cart", 2), ("test-cart", 3)])
        app = Prototype(cart_writer=cart)
        session = app.new_session("en")
        primary = {"sku": "primary", "price": 1500, "product_id": 1}
        tradeoffs = [
            {"constraint": "budget", "difference": 100},
            {"constraint": "delivery", "requested": "2026-12-05", "actual": "2026-12-08"},
        ]
        result = app.project_turn(app.sessions[session], {
            "decision": "RECOMMEND",
            "recommendation_result": {
                "status": "COMPLETE", "ranking_mode": "LLM",
                "stage_status": dict.fromkeys(("ASSESSMENT", "COMPARISON", "RANKING"), "PASS"),
                "top_matches": [{"candidate": primary}],
                "recommended_alternatives": [
                    {"candidate": {"sku": f"alternate-{i}", "price": 1600, "product_id": i + 2},
                     "deviations": [tradeoff], "documented_fit": "Verified fit.",
                     "criterion": "Firmness", "comparison_name": "Primary",
                     "comparison_fit": "has weaker documented fit", "comparison_price": 1500}
                    for i, tradeoff in enumerate(tradeoffs)
                ],
            },
        }, "live")
        self.assertEqual([card["tradeoff"] for card in result["alternatives"]], tradeoffs)
        for product in result["products"] + result["alternatives"]:
            self.assertTrue(product["can_add"])
            app.add_to_cart(session, product["sku"])
        self.assertEqual([call.args[:2] for call in cart.call_args_list],
                         [(1, "primary"), (2, "alternate-0"), (3, "alternate-1")])

    def test_live_recommendation_explains_verified_fit_and_unknown_fit(self):
        app = Prototype()
        entry = app.sessions[app.new_session("en")]
        match = {
            "candidate": {"sku": "4-1", "name": "Hush Graph Iced 1", "price": 1299},
            "ranking_rationale": "It has the lowest price among the ranked options. Side-sleeper suitability is unverified.",
            "preference_assessments": [
                {"reason": "The manufacturer documents a firm feel.", "evidence_refs": ["T3:1"],
                 "knowledge_status": "KNOWN"},
                {"reason": "Side-sleeper suitability is unverified.", "knowledge_status": "UNKNOWN"},
                {"reason": "Uncited fit claim.", "knowledge_status": "KNOWN"},
            ],
        }
        result = app.project_turn(entry, {"decision": "RECOMMEND", "recommendation_result": {
            "status": "COMPLETE", "ranking_mode": "LLM", "top_matches": [match],
            "stage_status": dict.fromkeys(("ASSESSMENT", "COMPARISON", "RANKING"), "PASS"),
        }}, "live")
        self.assertIn(match["ranking_rationale"], result["reply"])
        self.assertIn("manufacturer documents a firm feel", result["reply"])
        self.assertIn("Side-sleeper suitability is unverified", result["reply"])
        self.assertEqual(result["reply"].count("Side-sleeper suitability is unverified"), 1)
        self.assertNotIn("Uncited fit claim", result["reply"])

    async def test_resolved_size_does_not_block_recommendation_after_grouped_questions(self):
        patches = {
            "Help me find a mattress": {},
            "77479 and a couple of weeks from now": {
                "postal_code": "77479", "requested_delivery_date": "2099-12-13",
            },
            "King size is preferable": {"size": "king", "preferences": [{
                "raw_attribute": "King size", "value": "king", "operator": "eq",
                "source_type": "explicit_preference", "needs_clarification": True,
            }]},
            "3700": {"budget": 3700},
        }
        extract = AsyncMock(side_effect=lambda message, **context: patches[message])
        recommend = AsyncMock(return_value={"status": "COMPLETE"})
        graph = build_graph(
            extractor_callable=extract, intent_callable=AsyncMock(return_value={"intent": "DISCOVER"}),
            catalog_callable=empty_catalog, question_generator_callable=unavailable,
            conversational_callable=unavailable, recommendation_callable=recommend,
            preview_catalog=True, group_shopping_questions=True, contextual_extraction=True,
        )
        config = {"configurable": {"thread_id": "size-clarification-loop"}}
        for message, targets in zip(patches, (["size", "postal_code"], ["size"], ["budget"], [])):
            result = await graph.ainvoke({"customer_message": message}, config)
            if targets:
                self.assertEqual((result.get("grouped_question_targets")
                                  or [result["selected_question_target"]]), targets)
        self.assertIn("ZIP code", extract.await_args_list[1].kwargs["previous_question"])
        self.assertIn("budget", extract.await_args_list[3].kwargs["previous_question"])
        recommend.assert_awaited_once()
        request = recommend.await_args.args[0]
        self.assertEqual((request["size"], request["postal_code"], request["budget"]),
                         ("king", "77479", 3700))
        self.assertEqual(request["requirements"], [])

    def test_next_question_acknowledges_new_firmness_and_corrections_once(self):
        previous = {}
        result = {
            "decision":"ASK_QUESTION", "response":"What mattress size are you shopping for?",
            "customer_message":"I prefer a firmer feel",
            "requirements":{"preferences":[{
                "attribute":"firmness", "value":"firm", "operator":"eq",
                "source_type":"explicit_preference", "evidence":"I prefer a firmer feel",
            }]},
        }

        def reply():
            nonlocal previous
            current = result["requirements"]
            state = {**result, "customer_acknowledgment": acknowledge_update(
                previous, current, "en", result["customer_message"],
            )}
            previous = current
            return with_customer_acknowledgment(state, {})["response"] if state["customer_acknowledgment"] else result["response"]

        self.assertEqual(reply(), "I’ll keep your preference for a firmer feel in mind. "
                                  "What mattress size are you shopping for?")
        self.assertEqual(reply(), result["response"])
        result["customer_message"] = "I prefer a softer feel"
        result["requirements"] = {"preferences":[
            {**result["requirements"]["preferences"][0], "value":None, "operator":"unspecified",
             "needs_clarification":True, "evidence":result["customer_message"]},
        ]}
        self.assertIn("I’ll keep your preference for a softer feel in mind.", reply())

    def test_acknowledgment_preserves_exclusion_and_reply_language(self):
        message = "Pas de mousse mémoire"
        request = {"preferences":[{
            "attribute":"material_composition", "operator":"not_contains",
            "value":"memory foam", "source_type":"explicit_constraint", "evidence":message,
        }]}
        self.assertEqual(acknowledge_update({}, request, "fr", message),
                         "J’ai bien noté « Pas de mousse mémoire ».")
        self.assertEqual(acknowledge_update(request, request, "fr", message), "")
        self.assertEqual(acknowledge_update({}, request, "en", "hello"),
                         "I’ll keep that preference in mind.")

    async def test_shared_composer_acknowledges_preference_when_recommendation_withheld(self):
        message = "I prefer a firm mattress"
        graph = build_graph(
            extractor_callable=AsyncMock(return_value={
                "size":"queen", "budget":2500, "postal_code":"77479",
                "requested_delivery_date":"2099-06-15",
            }),
            intent_callable=AsyncMock(return_value={"intent":"BROWSE"}),
            recommendation_callable=AsyncMock(return_value={"status":"PARTIAL", "top_matches":[]}),
            conversational_callable=unavailable, preview_catalog=True,
        )
        config = {"configurable":{"thread_id":"preference-before-recommendation"}}
        first = await graph.ainvoke({"customer_message":message}, config)
        self.assertEqual(first["decision"], "RECOMMEND")
        self.assertTrue(first["response"].startswith("I’ll keep your preference for a firmer feel in mind. "))
        self.assertEqual(first["recommendation_result"]["top_matches"], [])
        second = await graph.ainvoke({"customer_message":message}, config)
        self.assertNotIn("I’ll keep your preference", second["response"])

    async def test_explanation_uses_last_question_instead_of_earlier_firmness(self):
        followup = "I do not know what that means"
        previous_question = "Do you have any material preferences or sensitivities?"
        context = AsyncMock(return_value={"intent":"GUIDANCE", "clarifies_last_question":True})
        source = {"chunk_id":"materials", "document_id":"doc", "content":
                  "Mattress comfort layers can be made of latex or memory foam."}
        knowledge = AsyncMock(return_value={"results":[source]})
        guidance = AsyncMock(return_value={
            "opening":"I meant what the mattress is made of.",
            "insights":[{"text":"Latex and memory foam are two examples. It’s fine if you have no preference.",
                         "source_ids":["materials"]}],
        })
        question = AsyncMock()
        graph = build_graph(
            extractor_callable=AsyncMock(return_value={}), intent_callable=context,
            knowledge_callable=knowledge, guidance_callable=guidance,
            question_generator_callable=question, contextual_questions=True,
        )
        config = {"configurable":{"thread_id":"explain-previous"}}
        graph.update_state(config, {
            "requirements":{"preferences":[{"attribute":"firmness", "value":"firm"}]},
            "conversation_turn":4, "question_history":[{
                "question":previous_question, "turn":4, "status":"ASKED",
                "target_attributes":["materials"],
            }],
        })
        result = await graph.ainvoke({"customer_message":followup}, config)
        context.assert_awaited_once()
        self.assertEqual(context.await_args.kwargs["previous_question"], previous_question)
        query = knowledge.await_args.args[0]
        self.assertIn(previous_question, query)
        self.assertNotIn("firmness:", query)
        self.assertIn("Latex and memory foam", result["response"])
        self.assertIsNone(result["next_question"])
        question.assert_not_awaited()

    async def test_catalog_preview_comes_after_size_and_zip_before_budget_or_date(self):
        patches = {"start": {}, "I prefer King": {"size":"king", "preferences":[{
            "attribute":None, "raw_attribute":"size", "value":"king", "operator":"eq",
            "source_type":"explicit_preference", "evidence":"I prefer King",
        }]}, "zip": {"postal_code":"77479"},
                   "budget": {"budget":4000}}

        async def extract(message):
            return patches[message]

        catalog = AsyncMock(return_value={"size":"king", "postal_code":"77479", "candidates":[{
            "sku":"king-option", "size":"king", "price":"1299", "name":"King option", "product_id": 15
        }]})
        recommend, atp = AsyncMock(), AsyncMock()
        async def classify(*args):
            return {"intent":"DISCOVER"}

        graph = build_graph(atp_callable=atp, extractor_callable=extract, intent_callable=classify,
                            catalog_callable=catalog, recommendation_callable=recommend, preview_catalog=True,
                            question_generator_callable=unavailable, conversational_callable=unavailable)
        config = {"configurable":{"thread_id":"catalog-preview"}}
        cart = unittest.mock.Mock(return_value=("test-cart", 1))
        app = Prototype(cart_writer=cart)
        session = app.new_session("en")
        for message, target in (("start","size"), ("I prefer King","postal_code"), ("zip","budget"),
                                ("budget","delivery_date")):
            result = await graph.ainvoke({"customer_message":message}, config)
            self.assertEqual(result["selected_question_target"], target)
            response = app.project_turn(app.sessions[session], result, "live")
            if message == "I prefer King":
                self.assertTrue(response["reply"].startswith("Let’s find you a king-size mattress. "))
                self.assertIn("ZIP code", response["reply"])
                self.assertNotIn("I prefer King", response["reply"])
            if message == "budget":
                self.assertTrue(response["reply"].startswith("Got it, up to $4,000. "))
            if message in {"zip", "budget"}:
                self.assertEqual(response["preview_products"][0]["sku"], "king-option")
                self.assertFalse(response["products"])
                self.assertTrue(response["preview_products"][0]["can_add"])
            else:
                self.assertFalse(response.get("preview_products"))
        self.assertEqual(catalog.await_args_list[0].kwargs, {"size":"king","postal_code":"77479","budget":None})
        atp.assert_not_awaited()
        recommend.assert_not_awaited()
        app.add_to_cart(session, "king-option")
        cart.assert_called_once_with(15, "king-option", None)

    async def test_live_side_sleeper_guidance_uses_metered_rag_and_cites_source(self):
        message = "I am a side sleeper. What kind of mattress should I be looking for?"
        source = {"chunk_id": "side-source", "document_id": "doc", "title": "Sleep positions",
                  "source_url": "https://example.com/side-sleep", "content": (
                      "Side sleepers often benefit from a comfort layer that cushions the shoulder "
                      "and hip while the support layer keeps the body aligned."
                  )}
        client = AsyncMock()
        client.__aenter__.return_value = client

        async def parse(**kwargs):
            self.assertIn("warm mattress sales associate", kwargs["messages"][0]["content"])
            draft = kwargs["response_format"](
                opening="For side sleeping, look at cushioning and support together.",
                insights=[{"text":"Look for cushioning at your shoulder and hip with enough support beneath.",
                           "source_ids":["side-source"]}],
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=draft))])

        client.chat.completions.parse = parse
        usage = EvaluationUsage(max_cost_usd=1)
        with patch("openai.AsyncOpenAI", return_value=client), \
             patch("agent.requirements_extractor.extract_requirements", new=AsyncMock(return_value={"sleep_position":"side"})), \
             patch("agent.conversation_policy.classify_intent", new=AsyncMock(return_value={"intent":"GUIDANCE"})), \
             patch("agent.knowledge_retrieval.search_knowledge_mcp", new=AsyncMock(return_value={"results":[source]})) as search:
            app = Prototype(ApiBudget(usage=usage))
            result = await app.turn(app.new_session("en"), message)
        search.assert_awaited_once()
        self.assertEqual(result["diagnostics"]["decision"], "PROVIDE_GUIDANCE")
        self.assertEqual(result["diagnostics"]["guidance_status"], "GROUNDED")
        self.assertEqual(result["education_sources"][0]["chunk_id"], "side-source")
        self.assertNotIn("source_url", result["education_sources"][0])
        self.assertIn("cushioning", result["reply"])
        self.assertGreater(usage.embedding_input, 0)
        self.assertGreater(usage.chat_input, 0)

    def test_bigcommerce_cart_uses_verified_variant_and_existing_cart(self):
        cart_id = "2bf3a54a-f2ab-4d2d-93c9-622dab53c693"
        catalog = SimpleNamespace(store_hash="test", access_token="unused",
                                  fetch_variants=lambda _: [{"sku":"3-2", "id":37}])
        requests = []

        def send(request, timeout):
            requests.append(request)
            return io.BytesIO(json.dumps({"data":{"id":cart_id, "line_items":{
                "physical_items":[{"variant_id":37, "quantity":len(requests)}]}}}).encode())

        self.assertEqual(add_cart_item(2, "3-2", catalog=catalog, send=send), (cart_id, 1))
        self.assertEqual(add_cart_item(2, "3-2", cart_id, catalog=catalog, send=send), (cart_id, 2))
        self.assertTrue(requests[0].full_url.endswith("/v3/carts"))
        self.assertTrue(requests[1].full_url.endswith(f"/v3/carts/{cart_id}/items"))
        self.assertEqual(json.loads(requests[1].data)["line_items"], [
            {"product_id":2,"variant_id":37,"quantity":1},
        ])
        with self.assertRaises(CartError):
            add_cart_item(2, "unlisted", catalog=catalog, send=send)
        self.assertEqual(len(requests), 2)

    async def test_replayed_matches_and_abstention(self):
        app = Prototype()
        result = await app.turn(app.new_session("en"), "Options please", "firm")
        self.assertEqual(result["products"][0]["price"], "999")
        self.assertEqual(result["diagnostics"]["decision"], "RECOMMEND")
        base = await app.turn(app.new_session("en"), "Options please", "base")
        options = {item["sku"]: item for item in base["products"]}
        self.assertIn("Medium firmness", options["3-2"]["matched_attributes"])
        self.assertNotIn("Medium firmness", options["3-1"]["matched_attributes"])
        self.assertTrue(options["3-2"]["reasons"])
        self.assertTrue(options["3-2"]["ranking_rationale"])
        result = await app.turn(app.new_session("fr"), "Sans mousse mémoire", "exclusion")
        self.assertIn("Je n’ai pas pu confirmer", result["reply"])
        self.assertEqual(result["diagnostics"]["status"], "PARTIAL")

    async def test_graph_retains_and_updates_customer_requirements(self):
        patches = {
            "first": {"size": "queen", "postal_code": "77479", "requested_delivery_date": "2026-12-04"},
            "second": {"budget": 3000},
            "third": {"budget": 1800},
        }
        calls = []

        async def extract(message):
            return patches[message]

        async def classify(*args):
            return {"intent": "BROWSE"}

        async def recommend(request):
            calls.append(request)
            if request["budget"] == 1800:
                raise RuntimeError("Simulated tool failure")
            return {"status": "PARTIAL"}

        graph = build_graph(extractor_callable=extract, intent_callable=classify, catalog_callable=empty_catalog,
                            recommendation_callable=recommend, question_generator_callable=unavailable,
                            conversational_callable=unavailable)
        config = {"configurable": {"thread_id": "prototype-test"}}
        first = await graph.ainvoke({"customer_message": "first"}, config)
        self.assertEqual(first["decision"], "ASK_QUESTION")
        self.assertEqual(first["selected_question_target"], "budget")
        second = await graph.ainvoke({"customer_message": "second"}, config)
        self.assertEqual(second["recommendation_result"]["status"], "PARTIAL")
        third = await graph.ainvoke({"customer_message": "third"}, config)
        self.assertEqual(third["recommendation_result"]["status"], "UNAVAILABLE")
        self.assertEqual([call["budget"] for call in calls], [3000, 1800])
        self.assertTrue(all(call["postal_code"] == "77479" for call in calls))

    def test_mandatory_unknown_never_displayed(self):
        result = {"status": "COMPLETE", "ranking_mode": "LLM",
                  "stage_status": dict.fromkeys(("ASSESSMENT", "COMPARISON", "RANKING"), "PASS"),
                  "requirements": [{"id": "R1", "requirement_type": "EXCLUSION"}],
                  "top_matches": [{"candidate": {"sku": "X", "price": "999"},
                                   "preference_assessments": [{"requirement_id": "R1",
                                                               "mandatory_satisfied": "UNKNOWN"}]}]}
        self.assertNotIn("999", render_recommendation(result, "en"))
