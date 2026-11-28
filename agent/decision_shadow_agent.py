"""E.1.2 standalone shadow Decision Agent; no LangGraph integration.

Caller supplies a minimized, policy-authorized DecisionSnapshot. This module
never mutates authoritative state and returns only diagnostics.
"""
from __future__ import annotations

import json
import os
from typing import Any, Callable

from pydantic import ValidationError

from agent.decision_shadow_contract import (
    DecisionProposal, DecisionSnapshot, ShadowComparison, validate_shadow_proposal,
)

SYSTEM_PROMPT = """You are the SHADOW decision agent for a mattress purchase advisor.
Your job is to independently propose the next decision, NOT to write a customer response.
You have no execution authority. Do not assume that the current deterministic
system's choice is correct; it is intentionally withheld from you.

Decision priorities:
- Identify the CURRENT customer intent before requesting any missing information.
- BOTH a valid mattress SKU size (twin, twin xl, full, queen, king, california king)
  AND a five-digit delivery ZIP are mandatory for NEED_CATALOG. Neither is
  mandatory for education or clarification. Delivery date, budget, firmness,
  cooling and other preferences are optional for catalog lookup.
- For explicit browse/compare/fulfillment intent, ask for missing SIZE first,
  then missing ZIP, before NEED_CATALOG.
  During discovery, obtain size to understand the product goal; consider
  valuable unanswered preference questions until the
  purchasing goal is understood. Do not wait passively on a missing ZIP.
- If the customer questions or declines providing ZIP, select CLARIFY_REQUEST
  so the composer can explain why it matters without pressuring the customer.
- If the customer says something ambiguous (e.g. 'something better'), clarify
  their meaning before requesting ZIP.
1. Interpret the customer's current request in the context of known requirements.
2. Never ask for information already known or already asked without a reason.
3. Prefer a high-information-value missing requirement when discovery is needed.
4. Honor explicit requests for explanations, clarification, browsing, and fulfillment.
5. Do not imply that catalog items, prices, stock, or delivery dates are verified
   unless provided as evidence. Never invent facts or tool results.
6. Select ONLY from permitted_actions. For ASK_QUESTION, select a question_target
   ONLY from ranked_questions[].slot; do not generate question wording.
7. If the snapshot has no feasible question target, choose another permitted action.
8. ready_for_recommendation is an advisory assessment, NOT authorization to show
   products. confidence is a subjective estimate, not a calibrated probability.
9. Provide a brief, concrete rationale. Do not expose hidden chain-of-thought.

Return the requested structured DecisionProposal only. Do not copy the baseline
or add user-facing text.
"""


def _model_payload(snapshot: DecisionSnapshot) -> dict[str, Any]:
    """Explicit allowlist prevents accidental serialization of additional state."""
    data = snapshot.model_dump(mode='json')
    return {key: data[key] for key in (
        'customer_message', 'resolved_customer_message', 'customer_intent',
        'requirements', 'information_needs', 'question_history',
        'ranked_questions', 'candidate_count', 'available_candidate_count',
        'delivery_date_resolution', 'clarification_route', 'recovered_goal',
        'permitted_actions',
    )}


def propose_decision(
    snapshot: DecisionSnapshot,
    *,
    client: Any | None = None,
    model: str | None = None,
) -> DecisionProposal:
    """Call the model once; errors propagate to the isolation wrapper below.

    Dependency-inject client for deterministic tests. No retries in this module.
    """
    if not snapshot.permitted_actions:
        raise ValueError('permitted_actions must be populated by policy')
    if client is None:
        from openai import OpenAI
        client = OpenAI(timeout=20.0, max_retries=0)
    response = client.beta.chat.completions.parse(
        model=model or os.getenv('MATTRESS_SHADOW_MODEL', 'gpt-4o-mini'),
        temperature=0,
        response_format=DecisionProposal,
        messages=[
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': json.dumps(_model_payload(snapshot), ensure_ascii=False)},
        ],
    )
    choice = response.choices[0]
    if getattr(choice.message, 'refusal', None):
        raise ValueError('model_refusal')
    proposal = choice.message.parsed
    if proposal is None:
        raise ValueError('empty_structured_proposal')
    return DecisionProposal.model_validate(proposal)


def evaluate_shadow(
    snapshot: DecisionSnapshot,
    *,
    baseline_action: str,
    baseline_question_target: str | None = None,
    proposer: Callable[[DecisionSnapshot], DecisionProposal] | None = None,
    enabled: bool = True,
) -> ShadowComparison:
    """Fail closed for shadow diagnostics; never alter baseline behavior.

    Note: E.1.3 must ensure this function is called from an isolated graph node
    and that its result is written only to shadow diagnostic state fields.
    """
    if not enabled:
        return ShadowComparison(
            baseline_action=baseline_action,
            baseline_question_target=baseline_question_target,
            shadow_status='DISABLED',
        )
    try:
        proposal = (proposer or propose_decision)(snapshot)
        proposal = DecisionProposal.model_validate(proposal)
        violations = validate_shadow_proposal(proposal, snapshot)
        return ShadowComparison(
            baseline_action=baseline_action,
            baseline_question_target=baseline_question_target,
            shadow_proposal=proposal,
            shadow_status='INVALID' if violations else 'VALID',
            action_agreement=(proposal.action == baseline_action),
            question_target_agreement=(
                proposal.question_target == baseline_question_target
                if proposal.action == 'ASK_QUESTION' and baseline_action == 'ASK_QUESTION'
                else None
            ),
            policy_violations=violations,
        )
    except Exception as exc:
        # Deliberately do not include exception text; SDK errors can contain request data.
        return ShadowComparison(
            baseline_action=baseline_action,
            baseline_question_target=baseline_question_target,
            shadow_status='ERROR',
            error_type=type(exc).__name__,
        )
