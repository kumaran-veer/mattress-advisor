"""E.3.3d.4: hard action eligibility independent of E.3.2 question ranking.

This is a policy boundary, not a next-action recommender. Never execute an LLM
proposal here; rejected proposals remain available for benchmark evaluation.
"""
from __future__ import annotations
from dataclasses import dataclass
from agent.parallel_decision import allowed_actions
from agent.shared_decision_context import SharedDecisionContext

@dataclass(frozen=True)
class ActionEligibility:
    eligible_actions: tuple[str, ...]
    excluded_actions: dict[str, tuple[str, ...]]

    def as_payload(self) -> dict:
        return {
            'eligible_actions': list(self.eligible_actions),
            'ineligible_action_reasons': {k: list(v) for k, v in self.excluded_actions.items()},
            'eligibility_notice': 'Hard execution prerequisites only; no action is recommended or ranked.',
        }


def derive_action_eligibility(context: SharedDecisionContext) -> ActionEligibility:
    reasons: dict[str, tuple[str, ...]] = {}
    allowed = allowed_actions(context)
    # Catalog-facing ASK_QUESTION requires an unanswered, non-declined mandatory
    # prerequisite or an available catalog to meaningfully differentiate.
    # This is a hard evidence boundary, not a score threshold or a ranking.
    # Discovery is intentionally excluded: it can ask exploratory questions.
    if 'ASK_QUESTION' in allowed and context.intent in {'BROWSE', 'COMPARE', 'FULFILLMENT'}:
        missing_askable = any(t not in context.declined_targets
                              for t in context.missing_catalog_requirements)
        if not missing_askable:
            if context.catalog_evidence_present and context.available_candidates == 0:
                reasons['ASK_QUESTION'] = ('no_available_candidates_to_differentiate',)
            elif not context.catalog_evidence_present and context.missing_catalog_requirements:
                reasons['ASK_QUESTION'] = ('all_missing_prerequisites_declined',)
    if 'NEED_CATALOG' in allowed:
        violations = []
        if context.catalog_evidence_present:
            violations.append('catalog_already_queried')
        for target in sorted(context.missing_catalog_requirements):
            violations.append('catalog_requires_valid_' + target)
        if violations:
            reasons['NEED_CATALOG'] = tuple(violations)
    if 'SHOW_PROVISIONAL' in allowed:
        violations = []
        if not context.catalog_evidence_present or context.available_candidates <= 0:
            violations.append('no_confirmed_available_candidates')
        if context.missing_catalog_requirements:
            violations.append('catalog_prerequisites_missing')
        if violations:
            reasons['SHOW_PROVISIONAL'] = tuple(violations)
    return ActionEligibility(tuple(sorted(allowed - reasons.keys())), reasons)
