"""Phase C: optional LLM question wording; deterministic selection stays in graph.

No product claims are authorized here. Validation checks format/target and some
obvious unsafe claims, but cannot prove semantic fidelity; fallback is mandatory.
"""
from __future__ import annotations
import re
from typing import Any
from pydantic import BaseModel, Field


class GeneratedQuestion(BaseModel):
    question: str = Field(description="One concise customer-facing question")
    target_attribute: str = Field(description="Exactly the selected canonical attribute")


def validate_question(payload: Any, expected_target: str) -> tuple[bool, str | None]:
    if not isinstance(payload, dict):
        return False, "not_structured"
    if payload.get("target_attribute") != expected_target:
        return False, "target_mismatch"
    q = payload.get("question")
    if not isinstance(q, str) or not 10 <= len(q.strip()) <= 220:
        return False, "invalid_length"
    if q != q.strip() or q.count("?") != 1 or not q.endswith("?"):
        return False, "not_one_question"
    if "\n" in q or re.search(r"\b(?:guaranteed|in stock|will arrive|clinically proven)\b", q, re.I):
        return False, "unsupported_claim_risk"
    return True, None


async def generate_question(*, target: str, fallback: str, requirements: dict,
                            question_history: list, kind: str = "DISCOVERY", structured_call=None) -> dict:
    """Default OpenAI generator. Inject a stub via build_graph for deterministic tests."""
    from langchain_openai import ChatOpenAI
    import json
    # Only supply minimized context; no customer identity or raw transcript.
    context = {
        "size": requirements.get("size"), "budget": requirements.get("budget"),
        "sleep_position": requirements.get("sleep_position"),
        "partner": requirements.get("partner"),
        "preferences": [
            {"attribute": p.get("attribute"), "value": p.get("value")}
            for p in requirements.get("preferences", []) if isinstance(p, dict)
        ][:12],
        "recent_question_targets": [h.get("target_attributes", []) for h in question_history[-4:]],
    }
    instruction = (
        "You are writing ONE short, natural mattress-shopping question. "
        "The planner has ALREADY selected the target attribute; do not choose another. "
        "Ask only about that target, using the provided fallback as semantic anchor. "
        "Keep neutral, accessible, non-leading wording; avoid technical jargon, "
        "assumptions about health, product specifications, availability, or guarantees. "
        "Do not ask for personal identifying information other than a delivery ZIP code when that is the selected target. "
        "If this is a clarification, preserve the exact clarification purpose. "
        "Follow the fallback's language. Ask directly and avoid repeating prior answers. "
        "Return target_attribute exactly as supplied."
    )
    messages = [
        ("system", instruction),
        ("human", json.dumps({"target_attribute": target, "fallback": fallback,
                              "kind": kind, "customer_context": context}, default=str)),
    ]
    if structured_call:
        result = await structured_call(GeneratedQuestion, messages)
    else:
        model = ChatOpenAI(model="gpt-4.1-mini", temperature=0).with_structured_output(
            GeneratedQuestion, method="json_schema"
        )
        result = await model.ainvoke(messages)
    return result.model_dump()
