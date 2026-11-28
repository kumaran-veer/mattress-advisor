"""E.3.3a: neutral decision evidence shared by deterministic and LLM evaluators.

No baseline decision, LLM output, raw catalog objects, or credentials enter this
contract. This module does not select an action or change the live graph.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping
from agent.catalog_candidate_analysis import CandidateAnalysis, QuestionSignal
from agent.catalog_policy import catalog_missing_requirements


@dataclass(frozen=True)
class QuestionEvidence:
    target: str
    score: float
    eligible: bool
    reason: str
    known_count: int
    verified_count: int
    inferred_count: int
    distinct_values: int
    differentiation: float
    evidence_factor: float


@dataclass(frozen=True)
class SharedDecisionContext:
    customer_message: str
    intent: str
    requirements: dict[str, Any]
    declined_targets: tuple[str, ...]
    missing_catalog_requirements: tuple[str, ...]
    total_candidates: int
    available_candidates: int
    candidate_warnings: tuple[str, ...]
    question_evidence: tuple[QuestionEvidence, ...]
    question_history: tuple[dict[str, Any], ...]
    catalog_evidence_present: bool

    def as_payload(self) -> dict[str, Any]:
        """Produce a detached, JSON-safe, identical input for both evaluators."""
        return {
            "customer_message": self.customer_message,
            "intent": self.intent,
            "requirements": _copy_json(self.requirements),
            "declined_targets": list(self.declined_targets),
            "missing_catalog_requirements": list(self.missing_catalog_requirements),
            "total_candidates": self.total_candidates,
            "available_candidates": self.available_candidates,
            "candidate_warnings": list(self.candidate_warnings),
            "question_evidence": [
                {
                    "target": q.target, "score": q.score, "eligible": q.eligible,
                    "reason": q.reason, "known_count": q.known_count,
                    "verified_count": q.verified_count, "inferred_count": q.inferred_count,
                    "distinct_values": q.distinct_values,
                    "differentiation": q.differentiation, "evidence_factor": q.evidence_factor,
                } for q in self.question_evidence
            ],
            "question_history": _copy_json(list(self.question_history)),
            "catalog_evidence_present": self.catalog_evidence_present,
        }


def _copy_json(value: Any) -> Any:
    """Reject non-JSON and mutable/custom runtime objects at the boundary."""
    if value is None or type(value) in (str, bool, int, float):
        if type(value) is float:
            from math import isfinite
            if not isfinite(value):
                raise ValueError("Non-finite number in decision context")
        return value
    if isinstance(value, (list, tuple)):
        return [_copy_json(v) for v in value]
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            raise ValueError("Context dictionary keys must be strings")
        return {k: _copy_json(v) for k, v in value.items()}
    raise ValueError(f"Unsupported decision-context value: {type(value).__name__}")


def build_shared_decision_context(
    *,
    customer_message: str,
    intent: str,
    requirements: Mapping[str, Any],
    analysis: CandidateAnalysis | None,
    question_history: tuple[Mapping[str, Any], ...] = (),
    declined_targets: tuple[str, ...] = (),
) -> SharedDecisionContext:
    """Create the common, non-authoritative evidence packet.

    `analysis=None` means no catalog was queried; it is not equivalent to a
    completed query returning zero candidates. No decision is made here.
    """
    if not isinstance(customer_message, str) or not customer_message.strip():
        raise ValueError("customer_message required")
    if intent not in {"DISCOVER", "GUIDANCE", "BROWSE", "FULFILLMENT", "COMPARE", "CLARIFY"}:
        raise ValueError("Unrecognized intent")
    req = _copy_json(dict(requirements))
    # Internal policy metadata must not leak into customer requirements.
    req = {k: v for k, v in req.items() if not k.startswith("_")}
    history = tuple(_copy_json(dict(item)) for item in question_history)
    declined = tuple(dict.fromkeys(declined_targets))
    if any(not isinstance(s, str) or not s for s in declined):
        raise ValueError("Invalid declined target")
    signals = () if analysis is None else tuple(
        QuestionEvidence(
            target=s.target, score=s.score, eligible=s.eligible and s.target not in declined,
            reason="CUSTOMER_DECLINED" if s.target in declined else s.reason,
            known_count=s.known_count, verified_count=s.verified_count,
            inferred_count=s.inferred_count, distinct_values=s.distinct_values,
            differentiation=s.differentiation, evidence_factor=s.evidence_factor,
        ) for s in analysis.signals
    )
    return SharedDecisionContext(
        customer_message=customer_message,
        intent=intent,
        requirements=req,
        declined_targets=declined,
        missing_catalog_requirements=tuple(catalog_missing_requirements(req)),
        total_candidates=0 if analysis is None else analysis.total_candidates,
        available_candidates=0 if analysis is None else analysis.available_candidates,
        candidate_warnings=() if analysis is None else analysis.warnings,
        question_evidence=signals,
        question_history=history,
        catalog_evidence_present=analysis is not None,
    )


def validate_decision_against_shared_context(
    action: str, question_target: str | None, context: SharedDecisionContext
) -> tuple[str, ...]:
    """Common hard-policy guard, not an action ranking or preference judgment.

    Future E.3.3b will apply this to both outputs. Other existing intent/date/
    refusal checks remain in the live policy and are not replaced here.
    """
    errors: list[str] = []
    if action == "NEED_CATALOG":
        errors.extend("catalog_requires_valid_" + key for key in context.missing_catalog_requirements)
    if action == "ASK_QUESTION":
        if not question_target:
            errors.append("missing_question_target")
        elif question_target in context.declined_targets:
            errors.append("question_target_declined")
        elif question_target in context.requirements and context.requirements[question_target] not in (None, ""):
            errors.append("question_target_already_answered")
    return tuple(errors)
