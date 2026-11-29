import unittest
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agent.graph import build_graph
from agent.prototype import Prototype, empty_catalog, unavailable
from agent.conversational_composer import acknowledge_update, with_customer_acknowledgment
from agent.prototype_contract import render_recommendation
from agent.prototype_cart import CartError, add_cart_item
from agent.recommendation_runtime import ApiBudget, EvaluationUsage


class PrototypeTests(unittest.IsolatedAsyncioTestCase):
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
            "sku":"king-option", "size":"king", "price":"1299", "name":"King option"
        }]})
        recommend, atp = AsyncMock(), AsyncMock()
        async def classify(*args):
            return {"intent":"DISCOVER"}

        graph = build_graph(atp_callable=atp, extractor_callable=extract, intent_callable=classify,
                            catalog_callable=catalog, recommendation_callable=recommend, preview_catalog=True,
                            question_generator_callable=unavailable, conversational_callable=unavailable)
        config = {"configurable":{"thread_id":"catalog-preview"}}
        app = Prototype()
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
                self.assertNotIn("can_add", response["preview_products"][0])
            else:
                self.assertFalse(response.get("preview_products"))
        self.assertEqual(catalog.await_args_list[0].kwargs, {"size":"king","postal_code":"77479","budget":None})
        atp.assert_not_awaited()
        recommend.assert_not_awaited()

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
