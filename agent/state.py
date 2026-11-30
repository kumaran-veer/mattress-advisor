from __future__ import annotations
from typing import Any, TypedDict

class AdvisorState(TypedDict, total=False):
    customer_message: str
    confirmed_choice: dict[str, str] | None
    customer_acknowledgment: str
    requirements: dict[str, Any]
    requirements_version: int
    delivery_date_resolution: dict[str, Any]
    candidates: list[dict[str, Any]]
    atp_cache: dict[str, dict[str, Any]]
    atp_results: dict[str, dict[str, Any]]
    next_question: str | None
    decision: str
    response: str
    trace: list[dict[str, Any]]
    information_needs: dict[str, dict[str, Any]]
    question_history: list[dict[str, Any]]
    conversation_turn: int
    selected_question_target: str | None
    grouped_question_targets: list[str]
    question_kind: str | None
    question_fallback: str | None
    customer_intent: str
    intent_source: str
    composer_attempts: int | None
    composer_diagnostics: list[dict[str, Any]]    

    knowledge_query: str | None
    knowledge_results: list[dict[str, Any]]
    knowledge_status: str

    guidance_status: str
    guidance_sources: list[dict[str, Any]]

    conversation_strategy: dict[str, Any] | None

    pending_clarification: dict[str, Any] | None
    clarification_route: str | None
    clarification_question: str | None
    resolved_customer_message: str | None
    recovered_goal: str | None

    response_plan: dict[str, Any] | None
    composer_status: str | None
    composer_reason: str | None

    shadow_comparison: dict[str, Any] | None
    shadow_latency_ms: float | None

    catalog_lookup_key: str | None
    catalog_status: str
    catalog_error: str | None
    catalog_evidence: dict[str, Any]
    catalog_warnings: list[str]

    atp_status: str
    atp_error: str | None
    fulfillment_summary: dict[str, Any]

    recommendation_evidence: dict[str, Any]
    recommendation_result: dict[str, Any] | None
    reply_language: str
