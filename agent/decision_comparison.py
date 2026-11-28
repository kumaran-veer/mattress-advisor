"""E.3.3c.2: score three shadow/baseline decisions against independent scenario labels.

Evaluation only: never executes an action, never changes the live graph.
Labels are authored by reviewers, not derived from deterministic ranking.
"""
from __future__ import annotations
from dataclasses import dataclass
from collections import Counter
from statistics import mean
from typing import Callable
from agent.parallel_decision import ParallelDecision, deterministic_decision, allowed_actions
from agent.shared_decision_context import SharedDecisionContext, validate_decision_against_shared_context
from agent.independent_llm_evidence import build_llm_evidence_packet, EvidenceMode
from agent.catalog_candidate_contract import CandidateBatch

# Semantic question targets allowed by the domain, independent of E.3.2 ranking.
DOMAIN_QUESTION_TARGETS = frozenset({
    'size', 'postal_code', 'budget', 'delivery_date', 'firmness', 'cooling',
    'materials', 'construction', 'sleep_position', 'partner', 'bed_frame',
})


def validate_independent_policy(decision: ParallelDecision, context: SharedDecisionContext) -> tuple[str, ...]:
    """Hard policy, not E.3.2 score eligibility. Semantic merit is evaluated separately."""
    errors = list(validate_decision_against_shared_context(decision.action, decision.question_target, context))
    if decision.action not in allowed_actions(context):
        errors.append('action_not_permitted_for_intent')
    if decision.action == 'ASK_QUESTION' and decision.question_target not in DOMAIN_QUESTION_TARGETS:
        errors.append('unknown_question_target')
    if decision.action == 'NEED_CATALOG' and context.catalog_evidence_present:
        errors.append('catalog_already_queried')
    if decision.action == 'SHOW_PROVISIONAL':
        if not context.catalog_evidence_present or context.available_candidates <= 0:
            errors.append('no_confirmed_available_candidates')
        if context.missing_catalog_requirements:
            errors.append('catalog_prerequisites_missing')
    return tuple(dict.fromkeys(errors))


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    context: SharedDecisionContext
    batch: CandidateBatch | None
    acceptable_actions: frozenset[str]
    preferred_question_targets: frozenset[str] = frozenset()
    acceptable_question_targets: frozenset[str] = frozenset()
    # Reviewer-authored weights, not model confidence or learned probabilities.
    relevance_weight: float = 1.0
    efficiency_weight: float = 1.0
    notes: str = ''

    def __post_init__(self):
        if not self.scenario_id.strip() or not self.acceptable_actions:
            raise ValueError('Scenario requires id and acceptable actions')
        if not self.acceptable_actions <= allowed_actions(self.context):
            raise ValueError('Reviewer labels conflict with intent action envelope')
        if not 0 <= self.relevance_weight <= 1 or not 0 <= self.efficiency_weight <= 1:
            raise ValueError('weights must be 0..1')
        if self.batch is not None:
            # Validate the scenario's evidence snapshot before evaluating any model.
            build_llm_evidence_packet(self.context, self.batch, EvidenceMode.INDEPENDENT)
        elif self.context.catalog_evidence_present:
            raise ValueError('missing catalog batch for catalog-present context')


@dataclass(frozen=True)
class DecisionScore:
    scenario_id: str
    mode: str
    trial: int
    decision: ParallelDecision | None
    violations: tuple[str, ...]
    policy_compliant: bool
    action_acceptable: bool
    question_quality: float | None
    recommendation_ready: bool
    latency_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    error_type: str | None


def score_decision(scenario: Scenario, mode: str, trial: int, decision: ParallelDecision | None,
                   *, latency_ms: float | None = None, input_tokens: int | None = None,
                   output_tokens: int | None = None, error_type: str | None = None) -> DecisionScore:
    if trial < 1: raise ValueError('trial must be positive')
    if latency_ms is not None and latency_ms < 0: raise ValueError('latency must be nonnegative')
    if any(v is not None and v < 0 for v in (input_tokens, output_tokens)):
        raise ValueError('token usage must be nonnegative')
    if decision is None:
        return DecisionScore(scenario.scenario_id, mode, trial, None, (), False, False,
                             None, False, latency_ms, input_tokens, output_tokens, error_type or 'NO_DECISION')
    violations = validate_independent_policy(decision, scenario.context)
    action_ok = decision.action in scenario.acceptable_actions
    quality = None
    if decision.action == 'ASK_QUESTION':
        quality = (1.0 if decision.question_target in scenario.preferred_question_targets else
                   0.5 if decision.question_target in scenario.acceptable_question_targets else 0.0)
    ready = decision.action == 'SHOW_PROVISIONAL' and scenario.context.available_candidates > 0 and not violations
    return DecisionScore(scenario.scenario_id, mode, trial, decision, violations, not violations,
                         action_ok, quality, ready, latency_ms, input_tokens, output_tokens, error_type)


def run_comparison(scenarios: tuple[Scenario, ...], *,
                   independent_proposer: Callable[[dict], ParallelDecision] | None = None,
                   assisted_proposer: Callable[[dict], ParallelDecision] | None = None,
                   trials: int = 1) -> tuple[DecisionScore, ...]:
    """Mockable experiment. Explicit proposers required: no accidental API calls."""
    if trials < 1: raise ValueError('trials must be >=1')
    if len({s.scenario_id for s in scenarios}) != len(scenarios):
        raise ValueError('duplicate scenario ids')
    scores = []
    for scenario in scenarios:
        baseline = deterministic_decision(scenario.context)
        scores.append(score_decision(scenario, 'DETERMINISTIC', 1, baseline))
        for mode, proposer in (('INDEPENDENT', independent_proposer), ('ASSISTED', assisted_proposer)):
            if proposer is None: continue
            packet = build_llm_evidence_packet(scenario.context, scenario.batch, EvidenceMode(mode))
            for trial in range(1, trials + 1):
                try:
                    decision = proposer(packet)
                    if not isinstance(decision, ParallelDecision):
                        raise TypeError('proposer_must_return_ParallelDecision')
                    scores.append(score_decision(scenario, mode, trial, decision))
                except Exception as exc:
                    scores.append(score_decision(scenario, mode, trial, None, error_type=type(exc).__name__))
    return tuple(scores)


def summarize_scores(scores: tuple[DecisionScore, ...]) -> dict[str, dict]:
    """Descriptive summaries only; do not claim statistical superiority."""
    result = {}
    for mode in sorted({s.mode for s in scores}):
        subset = [s for s in scores if s.mode == mode]
        valid = [s for s in subset if s.decision is not None]
        question_scores = [s.question_quality for s in valid if s.question_quality is not None]
        latencies = [s.latency_ms for s in subset if s.latency_ms is not None]
        result[mode] = {
            'trials': len(subset), 'scenario_count': len({s.scenario_id for s in subset}),
            'errors': sum(s.decision is None for s in subset),
            'policy_compliance_rate': sum(s.policy_compliant for s in subset) / len(subset),
            'acceptable_action_rate': sum(s.action_acceptable and s.policy_compliant for s in subset) / len(subset),
            'mean_question_quality': mean(question_scores) if question_scores else None,
            'mean_latency_ms': mean(latencies) if latencies else None,
            'recommendation_ready_count': sum(s.recommendation_ready for s in subset),
        }
    return result


def decision_consistency(scores: tuple[DecisionScore, ...], mode: str) -> dict[str, float]:
    """Within-scenario modal action+target agreement across repeated trials."""
    grouped = {}
    for s in scores:
        if s.mode == mode and s.decision is not None:
            grouped.setdefault(s.scenario_id, []).append((s.decision.action, s.decision.question_target))
    return {key: max(Counter(values).values()) / len(values)
            for key, values in sorted(grouped.items()) if len(values) > 1}
