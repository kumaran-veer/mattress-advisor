"""E.1.1 shadow-decision data contracts. No runtime or graph integration."""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

Action = Literal[
    'ASK_QUESTION', 'PROVIDE_GUIDANCE', 'NEED_CATALOG', 'CLARIFY_REQUEST',
    'SHOW_PROVISIONAL', 'AWAITING_INFORMATION', 'NEED_DELIVERY_CLARIFICATION',
    'EXPLAIN_AND_NEGOTIATE', 'INVALID_DELIVERY_LOCATION',
]
Intent = Literal['DISCOVER', 'GUIDANCE', 'BROWSE', 'FULFILLMENT', 'COMPARE', 'CLARIFY']

class QuestionOption(BaseModel):
    slot: str
    question: str
    score: float | None = None

class DecisionSnapshot(BaseModel):
    """Read-only facts supplied to the shadow model after authoritative decision.

    Do not pass complete internal state, raw credentials, caches or raw trace.
    """
    model_config = ConfigDict(extra='forbid')
    customer_message: str
    resolved_customer_message: str | None = None
    customer_intent: Intent
    requirements: dict[str, Any] = Field(default_factory=dict)
    information_needs: dict[str, Any] = Field(default_factory=dict)
    question_history: list[dict[str, Any]] = Field(default_factory=list)
    ranked_questions: list[QuestionOption] = Field(default_factory=list)
    candidate_count: int = Field(ge=0, default=0)
    available_candidate_count: int = Field(ge=0, default=0)
    delivery_date_resolution: dict[str, Any] = Field(default_factory=dict)
    clarification_route: str | None = None
    recovered_goal: str | None = None
    permitted_actions: list[Action] = Field(default_factory=list)

class DecisionProposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Action
    question_target: str | None = None
    proposed_question: str | None = None
    rationale: str = Field(min_length=1, max_length=400)
    missing_information: list[str] = Field(default_factory=list)
    ready_for_recommendation: bool
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode='after')
    def question_target_consistency(self):
        if self.action == 'ASK_QUESTION' and not self.question_target:
            raise ValueError('ASK_QUESTION requires question_target')
        if self.action not in ('ASK_QUESTION', 'CLARIFY_REQUEST') and self.question_target is not None:
            raise ValueError('question_target only allowed for question-producing actions')
        if self.action == 'CLARIFY_REQUEST' and not self.proposed_question:
            raise ValueError('CLARIFY_REQUEST requires proposed_question')
        if self.action not in ('ASK_QUESTION', 'CLARIFY_REQUEST') and self.proposed_question is not None:
            raise ValueError('proposed_question only allowed for question-producing actions')
        return self

class ShadowComparison(BaseModel):
    model_config = ConfigDict(extra='forbid')
    baseline_action: Action
    baseline_question_target: str | None = None
    shadow_proposal: DecisionProposal | None = None
    shadow_status: Literal['VALID', 'INVALID', 'ERROR', 'DISABLED']
    action_agreement: bool | None = None
    question_target_agreement: bool | None = None
    policy_violations: list[str] = Field(default_factory=list)
    error_type: str | None = None


def validate_shadow_proposal(proposal: DecisionProposal, snapshot: DecisionSnapshot) -> list[str]:
    """Deterministic checks; agreement is NOT proof of decision quality."""
    violations: list[str] = []
    if proposal.action not in snapshot.permitted_actions:
        violations.append('action_not_permitted')
    if proposal.action == 'NEED_CATALOG':
        from agent.catalog_policy import validate_catalog_action
        violations.extend(validate_catalog_action(proposal.action, snapshot.requirements))
    if proposal.action == 'ASK_QUESTION':
        eligible = {item.slot for item in snapshot.ranked_questions}
        if proposal.question_target not in eligible:
            violations.append('question_target_not_ranked_eligible')
    return violations
