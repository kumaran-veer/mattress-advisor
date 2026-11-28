from agent.beam_planner import rank_questions
from agent.graph import cache_key, build_graph
import asyncio

def test_beam_avoids_answered_slots():
    ranked = rank_questions({"sleep_position": "side"}, width=3, depth=2)
    assert ranked and all(r["slot"] != "sleep_position" for r in ranked)

def test_cache_key_uses_zip3():
    assert cache_key("SKU", "77479", 1, "2026-11-11") == cache_key("SKU", "77401", 1, "2026-11-11")

def test_graph_uses_atp_cache():
    calls = []
    async def fake_atp(items, zip_code, date):
        calls.append(items)
        return {"status": "SUCCESS", "results": [{"sku": i["sku"], "status": "AVAILABLE", "reason_code": "REQUESTED_DATE_FEASIBLE"} for i in items]}
    graph = build_graph(fake_atp)
    state = {"requirements": {"postal_code": "77479", "requested_delivery_date": "2026-11-11"}, "candidates": [{"sku": "TEST", "quantity": 1}]}
    first = asyncio.run(graph.ainvoke(state))
    second = asyncio.run(graph.ainvoke(first))
    assert len(calls) == 1
    assert second["trace"][-2]["cache_hits"] == 1
