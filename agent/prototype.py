"""Loopback chat for captured Mattress Advisor scenarios."""
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from agent.graph import build_graph

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "agent/prototype_web"
RUN = ROOT / "runs/ra025_live_20261128_cycle5"
PRODUCT_SHEETS = {
    "1": "176d68816779a13091f2aa230cc3c48e2fc753b1a919bf20e6e31b7e91bcac72-p001.png",
    "2": "176d68816779a13091f2aa230cc3c48e2fc753b1a919bf20e6e31b7e91bcac72-p002.png",
    "02541M": "11e316c33da5f4ed9affeb4888c139b36fa4d0282bae7a89bad501db4478ca0c-p003.png",
    "02542M": "11e316c33da5f4ed9affeb4888c139b36fa4d0282bae7a89bad501db4478ca0c-p004.png",
}
SCENARIOS = {
    "firm": ("S02", "A firm queen under $3,000"),
    "base": ("S06", "A queen for my adjustable base"),
    "exclusion": ("S05", "A queen without memory foam"),
}
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


def acknowledge_update(previous, current, language, message):
    """Reflect newly captured details without reinterpreting the customer's words."""
    french = language == "fr"
    preference_fields = ("attribute", "value", "operator", "constraint_type", "importance")

    def signature(item):
        return (tuple(item.get(key) for key in preference_fields),
                item.get("raw_attribute") if not item.get("attribute") else None,
                item.get("description") if item.get("value") is None else None)

    message = " ".join(message.split()).casefold()
    known = [signature(item) for item in previous.get("preferences", [])]
    added = [
        item for item in current.get("preferences", [])
        if item.get("source_type") in {"explicit_preference", "explicit_constraint"}
        and signature(item) not in known
    ]
    acknowledgments = []
    for item in added[:2]:
        firmness = {
            "firm": ("a firmer feel", "un accueil plus ferme"),
            "soft": ("a softer feel", "un accueil plus souple"),
            "medium": ("a medium feel", "un accueil intermédiaire"),
        }
        excerpt = " ".join((item.get("evidence") or "").split())
        stated_feel = {
            "i prefer a firmer feel": "firm",
            "i prefer a softer feel": "soft",
        }.get(excerpt.casefold().rstrip(".!")) if excerpt.casefold() in message else None
        if (item.get("attribute") == "firmness"
                and item.get("source_type") == "explicit_preference"
                and item.get("constraint_type") != "hard"):
            exact = item.get("operator") == "eq" and not item.get("needs_clarification")
            feel = firmness.get(stated_feel or (str(item.get("value")).casefold() if exact else ""))
            if feel:
                acknowledgments.append(f"Je note que vous préférez {feel[1]}." if french
                                       else f"I’ll keep your preference for {feel[0]} in mind.")
                continue
        # Use the customer's own words for exclusions, nuance and unfamiliar preferences.
        if 0 < len(excerpt) <= 110 and "?" not in excerpt and excerpt.casefold() in message:
            excerpt = excerpt.rstrip(".!")
            acknowledgments.append(f"J’ai bien noté « {excerpt} »." if french
                                   else f"I’ve noted “{excerpt}.”")
    if acknowledgments:
        return " ".join(acknowledgments)
    if added:
        return "J’ai bien noté cette préférence." if french else "I’ll keep that preference in mind."

    def changed(key):
        return current.get(key) is not None and current.get(key) != previous.get(key)

    if changed("budget") and isinstance(current["budget"], (int, float)):
        amount = f"{current['budget']:,.2f}".removesuffix(".00")
        return (f"Je note un budget maximal de {amount.replace(',', ' ').replace('.', ',')} $." if french
                else f"Got it, up to ${amount}.")
    if changed("size"):
        return "Je note la taille souhaitée." if french else f"Got it, {current['size']} size."
    if changed("postal_code"):
        return "Merci, j’ai le code postal." if french else "Thanks, I have the ZIP code."
    if changed("sleep_position") or changed("partner"):
        return "Merci, je tiendrai compte de vos habitudes de sommeil." if french else "Thanks, I’ll keep how you sleep in mind."
    return ""


class Prototype:
    def __init__(self, live_budget=None, cart_writer=None):
        self.sessions = {}
        self.cart_writer = cart_writer
        self.live_budget = live_budget
        self.metrics = []
        self.live_graph = self.build_live_graph() if live_budget else None
        self.requests = {case["id"]: case["request"] for case in json.loads(
            (ROOT / "docs/baseline_requests.json").read_text())}

    def new_session(self, language):
        if len(self.sessions) >= 24:
            raise ValueError("Restart the local prototype to clear session history.")
        session = uuid4().hex
        self.sessions[session] = {"language": language, "turns": 0}
        return session

    def build_live_graph(self):
        from openai import AsyncOpenAI
        from agent.conversation_policy import classify_intent
        from agent.guidance_composer import generate_consultative_guidance
        from agent.knowledge_retrieval import search_knowledge_mcp
        from agent.mcp_client import search_products_mcp
        from agent.question_generator import generate_question
        from agent.recommendation_agent import live
        from agent.requirements_extractor import extract_requirements

        async def structured(schema, messages):
            async with AsyncOpenAI(max_retries=0, timeout=45) as client:
                async def parse(**kwargs):
                    kwargs["response_format"] = schema
                    return await client.chat.completions.parse(**kwargs)

                response = await self.live_budget.request(parse, {
                    "model": "gpt-4.1-mini", "max_completion_tokens": 2048, "temperature": 0,
                    "messages": [{"role": "user" if role == "human" else role, "content": content}
                                 for role, content in messages],
                    "response_format": schema.model_json_schema(),
                }, "PROTOTYPE_CONVERSATION", self.metrics)
                parsed = response.choices[0].message.parsed
                if parsed is None:
                    raise ValueError("Structured conversation response unavailable")
                return parsed

        async def extract(message):
            return await extract_requirements(message, datetime.now(ZoneInfo("America/Chicago")).date(),
                                              structured_call=structured)

        async def classify(message, requirements, **context):
            return await classify_intent(message, requirements, structured_call=structured, **context)

        async def recommend(request):
            result = await live(request, api_budget=self.live_budget)
            self.metrics.extend(result.get("api_metrics", []))
            return result

        async def retrieve_education(query, top_k):
            self.live_budget.reserve_embedding(query)
            return await asyncio.wait_for(search_knowledge_mcp(query, top_k), timeout=45)

        async def summarize_education(**kwargs):
            return await generate_consultative_guidance(**kwargs, structured_call=structured)

        async def phrase_question(**kwargs):
            if kwargs["target"] in {"size", "postal_code", "budget", "delivery_date"}:
                return {"target_attribute": kwargs["target"], "question": kwargs["fallback"]}
            return await generate_question(**kwargs, structured_call=structured)

        return build_graph(extractor_callable=extract, intent_callable=classify, catalog_callable=search_products_mcp,
                           knowledge_callable=retrieve_education, guidance_callable=summarize_education,
                           question_generator_callable=phrase_question, conversational_callable=unavailable,
                           recommendation_callable=recommend, preview_catalog=True, contextual_questions=True)

    async def turn(self, session, message, scenario=None):
        entry = self.sessions[session]
        if entry["turns"] >= 20:
            raise ValueError("Start a new conversation to continue.")
        entry["turns"] += 1
        entry["options"] = {}
        language = entry["language"]
        if self.live_graph and not scenario:
            try:
                result = await self.live_graph.ainvoke({"customer_message": message, "reply_language": language},
                                                       config={"configurable": {"thread_id": session}})
            except Exception as exc:
                return {"reply": ("Ce tour n’a pas pu être traité." if language == "fr"
                                  else "I couldn’t process this turn. Please try again."),
                        "handoff": True, "diagnostics": {"mode": "live", "error": type(exc).__name__}}
            return self.project_turn(entry, result, "live")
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
        from agent.prototype_contract import validated_options

        recommendation = result.get("recommendation_result") or {}
        requirements = {item["id"]: item for item in recommendation.get("requirements", [])}
        products = []
        if validated_options(recommendation):
            for match in recommendation["top_matches"]:
                candidate = match["candidate"]
                sku = candidate["sku"]
                entry["options"][sku] = candidate.get("product_id")
                parent = match.get("product_sku") or candidate.get("product_sku")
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
                products.append({"sku": sku, "name": candidate.get("name") or sku, "price": candidate["price"],
                                 "image": f"/product-sheet/{parent}" if parent in PRODUCT_SHEETS else None,
                                 "matched_attributes": matched_attributes,
                                 "reasons": reasons, "can_add": bool(self.cart_writer and entry["options"][sku])})
        turn = project_turn(result, mode)
        if mode == "live":
            current = result.get("requirements", {})
            previous = entry.get("requirements", {})
            entry["requirements"] = current
            if not products and result.get("decision") in {
                "ASK_QUESTION", "CLARIFY_REQUEST", "NEED_DELIVERY_CLARIFICATION",
            }:
                acknowledgment = acknowledge_update(previous, current, entry["language"],
                                                    result.get("customer_message", ""))
                if acknowledgment:
                    turn["reply"] = f"{acknowledgment} {turn['reply']}"
        if products:
            french = entry["language"] == "fr"
            turn["reply"] = ("Voici les options pour ce prototype. La livraison est simulée." if french
                             else "Here are the options for this prototype. Delivery is simulated.")
        turn["products"] = products
        if (mode == "live" and result.get("decision") == "ASK_QUESTION"
                and result.get("selected_question_target") in {"budget", "delivery_date"}
                and result.get("catalog_status") == "RETRIEVED"):
            turn["preview_products"] = [
                {"sku": candidate["sku"], "name": candidate.get("name") or candidate["sku"],
                 "price": candidate.get("price"),
                 "image": f"/product-sheet/{candidate['product_sku']}" if candidate.get("product_sku") in PRODUCT_SHEETS else None}
                for candidate in result.get("candidates", [])[:3]
            ]
        turn["handoff"] = not products and (result.get("decision") == "RECOMMEND"
                                            or result.get("guidance_status") in {"NO_EVIDENCE", "UNAVAILABLE"})
        return turn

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
            "education_sources": result.get("guidance_sources", []) if result.get("decision") == "PROVIDE_GUIDANCE" else [],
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


def serve(port, live_log=None, test_cart=False, max_cost_usd=5.0):
    from agent.recommendation_runtime import ApiBudget, EvaluationUsage

    from agent.prototype_cart import CartError, add_cart_item

    app = Prototype(ApiBudget(usage=EvaluationUsage(max_cost_usd=max_cost_usd)) if live_log else None,
                    add_cart_item if test_cart else None)
    runner = asyncio.Runner()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def send_data(self, data, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/mode":
                self.send_data(json.dumps({"live": bool(live_log)}).encode(), "application/json")
                return
            if self.path.startswith("/product-sheet/"):
                name = PRODUCT_SHEETS.get(self.path.removeprefix("/product-sheet/"))
                if name:
                    asset = ROOT / "runs/manufacturer_test_001/images" / name
                    if asset.is_file():
                        self.send_data(asset.read_bytes(), "image/png")
                        return
            if self.path in ASSETS:
                name, content_type = ASSETS[self.path]
                self.send_data((WEB / name).read_bytes(), f"{content_type}; charset=utf-8")
            else:
                self.send_error(404)

        def do_POST(self):
            origin = self.headers.get("Origin")
            if (self.headers.get("Host") not in {f"localhost:{port}", f"127.0.0.1:{port}"}
                    or origin not in {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
                    or self.headers.get_content_type() != "application/json"):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError
                payload = json.loads(self.rfile.read(size))
                if self.path == "/session" and payload.get("language") in {"en", "fr"}:
                    result = {"session": app.new_session(payload["language"])}
                elif self.path == "/cart" and payload.get("session") in app.sessions:
                    result = app.add_to_cart(payload["session"], payload["sku"])
                elif self.path == "/turn" and payload.get("session") in app.sessions:
                    message = payload["message"]
                    scenario = payload.get("scenario")
                    if not isinstance(message, str) or not 0 < len(message.strip()) <= 1500:
                        raise ValueError
                    if scenario is not None and scenario not in SCENARIOS:
                        raise ValueError
                    result = runner.run(app.turn(payload["session"], message, scenario))
                    if live_log:
                        from dataclasses import asdict
                        usage = app.live_budget.usage
                        live_log.write_text(json.dumps({**asdict(usage), "estimated_cost_usd": usage.estimated_cost,
                                                       "api_metrics": app.metrics}, indent=2))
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
    parser.add_argument("--max-cost-usd", type=float, default=5.0, help="Hard reservation limit for this live process")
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
    serve(args.port, args.live_log, args.test_cart, args.max_cost_usd)
