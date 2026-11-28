"""E.1.3: isolated shadow diagnostics for the existing LangGraph workflow.

The shadow agent is advisory only. Never return authoritative state fields.
"""
from __future__ import annotations
from .catalog_policy import catalog_zip_ready, catalog_size_ready, catalog_ready
from .conversation_policy import zip_conversation_act
import asyncio
import time
from typing import Any, Callable
from agent.decision_shadow_contract import DecisionSnapshot, QuestionOption, ShadowComparison
from agent.decision_shadow_agent import evaluate_shadow
from agent.beam_planner import rank_questions

ACTIONS = {
    'ASK_QUESTION', 'PROVIDE_GUIDANCE', 'NEED_CATALOG', 'CLARIFY_REQUEST',
    'SHOW_PROVISIONAL', 'AWAITING_INFORMATION', 'NEED_DELIVERY_CLARIFICATION',
    'EXPLAIN_AND_NEGOTIATE', 'INVALID_DELIVERY_LOCATION',
}


def _eligible_questions(state: dict) -> list[QuestionOption]:
    ranked = rank_questions(state.get('requirements') or {},
                            information_needs=state.get('information_needs') or {})
    result = []
    for item in ranked:
        if not isinstance(item, dict) or not item.get('slot') or not item.get('question'):
            continue
        score = item.get('score')
        result.append(QuestionOption(slot=str(item['slot']), question=str(item['question']),
                                     score=float(score) if isinstance(score, (int, float)) else None))
    # Delivery clarification targets are determined by the existing policy,
    # independently of the generic discovery ranker.
    req = state.get('requirements') or {}
    needs = state.get('information_needs') or {}
    if not catalog_size_ready(req) and state.get('customer_intent') != 'GUIDANCE':
        result.append(QuestionOption(slot='size', question='What mattress size are you shopping for?'))
    if not catalog_zip_ready(req) and state.get('customer_intent') != 'GUIDANCE':
        if True:  # previously asked is still eligible when the customer explicitly wants products
            result.append(QuestionOption(slot='postal_code', question='What ZIP code should we check for delivery?'))
    resolution = req.get('delivery_date_resolution') or {}
    if (state.get('customer_intent') == 'FULFILLMENT'
            and resolution.get('status') in ('AMBIGUOUS', 'INVALID', 'UNSUPPORTED')
            and catalog_ready(req) and needs.get('delivery_date', {}).get('status') != 'ASKED'):
        result.append(QuestionOption(slot='delivery_date', question='What delivery date would work for you?'))
    return list({q.slot: q for q in result}.values())


def _permitted_actions(state: dict, questions: list[QuestionOption]) -> list[str]:
    """Conservative independent authorization, not a copy of baseline decision.

    These are E.1 shadow guardrails, not a replacement for conversation_policy.
    """
    baseline = state.get('decision')
    if baseline == 'INVALID_DELIVERY_LOCATION':
        return ['INVALID_DELIVERY_LOCATION']
    if state.get('clarification_route') == 'CLARIFY_REQUEST':
        return ['CLARIFY_REQUEST']
    intent = state.get('customer_intent') or 'DISCOVER'
    req = state.get('requirements') or {}
    needs = state.get('information_needs') or {}
    candidates = state.get('candidates') or []
    results = state.get('atp_results') or {}
    resolution = req.get('delivery_date_resolution') or {}
    if intent == 'FULFILLMENT' and resolution.get('status') in ('AMBIGUOUS', 'INVALID', 'UNSUPPORTED'):
        if not catalog_ready(req):
            return ['ASK_QUESTION'] if any(q.slot in ('size', 'postal_code') for q in questions) else ['CLARIFY_REQUEST']
        if needs.get('delivery_date', {}).get('status') != 'ASKED':
            return ['ASK_QUESTION'] if any(q.slot == 'delivery_date' for q in questions) else ['NEED_DELIVERY_CLARIFICATION']
        return ['NEED_DELIVERY_CLARIFICATION']
    if intent == 'GUIDANCE':
        return ['PROVIDE_GUIDANCE']
    if not catalog_zip_ready(req) and zip_conversation_act(state.get('customer_message') or ''):
        return ['CLARIFY_REQUEST']
    if not catalog_ready(req) and intent in ('BROWSE', 'COMPARE', 'FULFILLMENT'):
        return ['ASK_QUESTION']
    if not catalog_ready(req) and intent == 'DISCOVER':
        return ['ASK_QUESTION']
    if intent in ('BROWSE', 'COMPARE'):
        return ['SHOW_PROVISIONAL'] if candidates else ['NEED_CATALOG']
    if candidates and results:
        if any(r.get('status') == 'AVAILABLE' for r in results.values()):
            return ['SHOW_PROVISIONAL']
        return ['EXPLAIN_AND_NEGOTIATE']
    return (['ASK_QUESTION', 'NEED_CATALOG'] if questions else ['NEED_CATALOG'])


def make_shadow_snapshot(state: dict) -> DecisionSnapshot:
    questions = _eligible_questions(state)
    req = state.get('requirements') or {}
    candidates = state.get('candidates') or []
    results = state.get('atp_results') or {}
    # If the policy requires a fulfillment-specific target, do not expose
    # unrelated discovery questions as eligible alternatives.
    resolution = req.get('delivery_date_resolution') or {}
    if state.get('customer_intent') == 'FULFILLMENT' and resolution.get('status') in ('AMBIGUOUS', 'INVALID', 'UNSUPPORTED') and catalog_ready(req):
        questions = [q for q in questions if q.slot == 'delivery_date']
    elif not catalog_ready(req) and state.get('customer_intent') in ('BROWSE', 'COMPARE', 'FULFILLMENT'):
        target = 'size' if not catalog_size_ready(req) else 'postal_code'
        questions = [q for q in questions if q.slot == target]
    return DecisionSnapshot(
        customer_message=state.get('customer_message') or '',
        resolved_customer_message=state.get('resolved_customer_message'),
        customer_intent=state.get('customer_intent') or 'DISCOVER',
        requirements=req,
        information_needs=state.get('information_needs') or {},
        question_history=state.get('question_history') or [],
        ranked_questions=questions,
        candidate_count=len(candidates),
        available_candidate_count=sum(1 for r in results.values() if r.get('status') == 'AVAILABLE'),
        delivery_date_resolution=state.get('delivery_date_resolution') or {},
        clarification_route=state.get('clarification_route'),
        recovered_goal=state.get('recovered_goal'),
        permitted_actions=_permitted_actions(state, questions),
    )


async def run_shadow_diagnostic(state: dict, *, enabled: bool = False,
                                proposer: Callable | None = None) -> dict:
    """Only two names are returned; no baseline mutations, even on exceptions.

    The SDK's own 20s timeout applies to the default proposer. The async
    wait_for bound also covers injected blocking test proposers (in a thread).
    Cancellation does not forcibly terminate an already-running thread; keep
    proposers free of side effects.
    """
    start = time.perf_counter()
    baseline = state.get('decision')
    if baseline not in ACTIONS:
        return {'shadow_comparison': None, 'shadow_latency_ms': 0.0}
    if not enabled:
        result = ShadowComparison(baseline_action=baseline,
            baseline_question_target=state.get('selected_question_target'),
            shadow_status='DISABLED')
    else:
        try:
            snapshot = make_shadow_snapshot(state)
            result = await asyncio.wait_for(asyncio.to_thread(
                evaluate_shadow, snapshot, baseline_action=baseline,
                baseline_question_target=state.get('selected_question_target'),
                proposer=proposer), timeout=25.0)
        except Exception as exc:
            result = ShadowComparison(baseline_action=baseline,
                baseline_question_target=state.get('selected_question_target'),
                shadow_status='ERROR', error_type=type(exc).__name__)
    return {'shadow_comparison': result.model_dump(mode='json'),
            'shadow_latency_ms': round((time.perf_counter()-start)*1000, 1)}
