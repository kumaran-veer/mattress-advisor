"""E.3.3b isolated, parallel decision evaluation; does not rewire LangGraph.

Deterministic baseline and independent LLM shadow consume the same neutral
E.3.3a context. Shared policy guards validate both outputs. No side effects.
"""
from __future__ import annotations
import json
import os
from dataclasses import dataclass
from typing import Any, Callable
from agent.shared_decision_context import SharedDecisionContext, validate_decision_against_shared_context

ACTIONS = frozenset({
    "ASK_QUESTION", "PROVIDE_GUIDANCE", "NEED_CATALOG", "CLARIFY_REQUEST",
    "SHOW_PROVISIONAL", "AWAITING_INFORMATION", "NEED_DELIVERY_CLARIFICATION",
    "EXPLAIN_AND_NEGOTIATE", "INVALID_DELIVERY_LOCATION",
})
CATALOG_INTENTS = frozenset({"BROWSE", "COMPARE", "FULFILLMENT"})
QUESTION_INTENTS = frozenset({"DISCOVER"})
GUIDANCE_INTENTS = frozenset({"GUIDANCE"})
# Explicitly an experiment parameter, not a learned probability.
DEFAULT_QUESTION_THRESHOLD = 35.0


@dataclass(frozen=True)
class ParallelDecision:
    action: str
    question_target: str | None
    rationale: str
    ready_for_recommendation: bool

    def __post_init__(self):
        if self.action not in ACTIONS:
            raise ValueError("Unknown action")
        if (self.action == "ASK_QUESTION") != (self.question_target is not None):
            raise ValueError("ASK_QUESTION requires target; other actions must not have one")
        if not self.rationale.strip():
            raise ValueError("Decision rationale required")


@dataclass(frozen=True)
class ParallelEvaluation:
    deterministic: ParallelDecision
    deterministic_violations: tuple[str, ...]
    shadow: ParallelDecision | None
    shadow_status: str
    shadow_violations: tuple[str, ...]
    shadow_error: str | None
    action_agreement: bool | None
    target_agreement: bool | None


def allowed_actions(context: SharedDecisionContext) -> frozenset[str]:
    """Intent-first action envelope. Ambiguity/date/refusal guards remain in live graph."""
    if context.intent == "GUIDANCE":
        return frozenset({"PROVIDE_GUIDANCE"})
    if context.intent == "CLARIFY":
        return frozenset({"CLARIFY_REQUEST"})
    if context.intent == "DISCOVER":
        return frozenset({"ASK_QUESTION", "AWAITING_INFORMATION", "NEED_CATALOG"})
    if context.intent in CATALOG_INTENTS:
        return frozenset({"ASK_QUESTION", "NEED_CATALOG", "SHOW_PROVISIONAL", "AWAITING_INFORMATION"})
    return frozenset({"CLARIFY_REQUEST"})


def valid_question_targets(context: SharedDecisionContext) -> frozenset[str]:
    """Mandatory missing targets plus evidence-backed optional questions."""
    targets = set(context.missing_catalog_requirements)
    targets.update(q.target for q in context.question_evidence if q.eligible and q.score > 0)
    targets.difference_update(context.declined_targets)
    targets = {t for t in targets if context.requirements.get(t) in (None, "")}
    return frozenset(targets)


def deterministic_decision(
    context: SharedDecisionContext, *, question_threshold: float = DEFAULT_QUESTION_THRESHOLD
) -> ParallelDecision:
    if not 0 <= question_threshold <= 100:
        raise ValueError("question_threshold must be 0..100")
    if context.intent == "GUIDANCE":
        return ParallelDecision("PROVIDE_GUIDANCE", None, "Current intent requests guidance", False)
    if context.intent == "CLARIFY":
        return ParallelDecision("CLARIFY_REQUEST", None, "Current intent requests clarification", False)

    if context.intent in CATALOG_INTENTS:
        for target in context.missing_catalog_requirements:
            if target not in context.declined_targets:
                return ParallelDecision("ASK_QUESTION", target, "Mandatory catalog prerequisite missing", False)
        if context.missing_catalog_requirements:
            return ParallelDecision("AWAITING_INFORMATION", None, "Mandatory catalog prerequisite declined", False)
        if not context.catalog_evidence_present:
            return ParallelDecision("NEED_CATALOG", None, "Ready for first catalog lookup", False)
        if context.available_candidates == 0:
            return ParallelDecision("AWAITING_INFORMATION", None, "No confirmed available candidates; no fabricated recommendations", False)
        # An explicit browse request is not held hostage to optional questions.
        if context.intent == "BROWSE":
            return ParallelDecision("SHOW_PROVISIONAL", None, "Explicit browse intent and confirmed available candidates", True)

    if context.intent == "DISCOVER" and not context.catalog_evidence_present:
        # Preserve discovery-first: evidence absent does not force ZIP collection.
        for target in ("size",):
            if target in context.missing_catalog_requirements and target not in context.declined_targets:
                return ParallelDecision("ASK_QUESTION", target, "Understand requested mattress size", False)
        if not context.missing_catalog_requirements:
            return ParallelDecision("NEED_CATALOG", None, "Gather catalog evidence for next-best-question", False)
        return ParallelDecision("AWAITING_INFORMATION", None, "Awaiting more discovery information", False)

    eligible = sorted(
        (q for q in context.question_evidence
         if q.eligible and q.target in valid_question_targets(context) and q.score >= question_threshold),
        key=lambda q: (-q.score, q.target),
    )
    if eligible:
        return ParallelDecision("ASK_QUESTION", eligible[0].target,
                                "Highest evidence-backed catalog differentiation", False)
    if context.available_candidates > 0:
        return ParallelDecision("SHOW_PROVISIONAL", None, "No unanswered question meets stopping threshold", True)
    if context.catalog_evidence_present:
        return ParallelDecision("AWAITING_INFORMATION", None, "No confirmed available candidates", False)
    return ParallelDecision("AWAITING_INFORMATION", None, "Insufficient evidence to proceed", False)


def validate_parallel_decision(decision: ParallelDecision, context: SharedDecisionContext) -> tuple[str, ...]:
    violations = list(validate_decision_against_shared_context(decision.action, decision.question_target, context))
    if decision.action not in allowed_actions(context):
        violations.append("action_not_permitted_for_intent")
    if decision.action == "ASK_QUESTION" and decision.question_target not in valid_question_targets(context):
        violations.append("question_target_not_eligible")
    if decision.action == "SHOW_PROVISIONAL":
        if not context.catalog_evidence_present or context.available_candidates == 0:
            violations.append("no_confirmed_available_candidates")
        if context.missing_catalog_requirements:
            violations.append("catalog_prerequisites_missing")
    if decision.action == "NEED_CATALOG" and context.catalog_evidence_present:
        violations.append("catalog_already_queried")
    return tuple(dict.fromkeys(violations))


SHADOW_SYSTEM_PROMPT = """You are an INDEPENDENT shadow Decision Agent for a mattress advisor.
You receive the same neutral evidence packet as the deterministic evaluator.
Do not write customer-facing text. Do not infer unseen catalog data.
Interpret CURRENT intent first. Size and five-digit ZIP are mandatory before
NEED_CATALOG; education/clarification is not blocked by either.
Available candidate counts and question evidence are observations, not commands.
Consider score, evidence quality, customer wording, and interaction efficiency.
A score is a heuristic, NOT probability of preference or satisfaction.
Do not repeatedly ask answered or declined questions. Honor explicit browsing.
Never recommend products if no confirmed available candidates.
Return a structured ParallelProposal with a brief decision justification, not
hidden chain-of-thought. Never assume the deterministic choice is correct."""


def shadow_decision(
    context: SharedDecisionContext, *, client: Any | None = None, model: str | None = None
) -> ParallelDecision:
    """Live LLM implementation; structured output, no baseline decision in prompt."""
    from pydantic import BaseModel, Field, ConfigDict
    class ParallelProposal(BaseModel):
        model_config = ConfigDict(extra="forbid")
        action: str
        question_target: str | None
        rationale: str = Field(min_length=1, max_length=400)
        ready_for_recommendation: bool
    if client is None:
        from openai import OpenAI
        client = OpenAI(timeout=20.0, max_retries=0)
    packet = context.as_payload()
    packet["permitted_actions"] = sorted(allowed_actions(context))
    packet["eligible_question_targets"] = sorted(valid_question_targets(context))
    response = client.beta.chat.completions.parse(
        model=model or os.getenv("MATTRESS_SHADOW_MODEL", "gpt-4o-mini"),
        temperature=0,
        response_format=ParallelProposal,
        messages=[
            {"role": "system", "content": SHADOW_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(packet, ensure_ascii=False, allow_nan=False)},
        ],
    )
    message = response.choices[0].message
    if getattr(message, "refusal", None):
        raise ValueError("model_refusal")
    if message.parsed is None:
        raise ValueError("empty_structured_proposal")
    p = ParallelProposal.model_validate(message.parsed)
    return ParallelDecision(p.action, p.question_target, p.rationale, p.ready_for_recommendation)


def compare_parallel(
    context: SharedDecisionContext,
    *,
    proposer: Callable[[SharedDecisionContext], ParallelDecision] | None = None,
    shadow_enabled: bool = False,
    question_threshold: float = DEFAULT_QUESTION_THRESHOLD,
) -> ParallelEvaluation:
    """No authority transfer: shadow failures are isolated; both decisions validated."""
    baseline = deterministic_decision(context, question_threshold=question_threshold)
    base_violations = validate_parallel_decision(baseline, context)
    if not shadow_enabled:
        return ParallelEvaluation(baseline, base_violations, None, "DISABLED", (), None, None, None)
    try:
        shadow = (proposer or shadow_decision)(context)
        if not isinstance(shadow, ParallelDecision):
            raise TypeError("shadow must return ParallelDecision")
        violations = validate_parallel_decision(shadow, context)
        return ParallelEvaluation(
            baseline, base_violations, shadow, "INVALID" if violations else "VALID",
            violations, None, baseline.action == shadow.action,
            baseline.question_target == shadow.question_target,
        )
    except Exception as exc:
        return ParallelEvaluation(baseline, base_violations, None, "ERROR", (),
                                  type(exc).__name__, None, None)
