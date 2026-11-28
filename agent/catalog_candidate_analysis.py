"""E.3.2: deterministic, explainable candidate differentiation signals.

Scores are heuristics, NOT probabilities or expected information gain. The Decision
Agent will decide whether/when to use them in E.3.3.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from math import log
from typing import Mapping
from agent.catalog_candidate_contract import Availability, CandidateBatch, EvidenceStatus

FIELDS = ('budget', 'firmness', 'construction', 'cooling', 'materials')

@dataclass(frozen=True)
class QuestionSignal:
    target: str
    score: float
    eligible: bool
    reason: str
    candidate_count: int
    known_count: int
    verified_count: int
    inferred_count: int
    distinct_values: int
    differentiation: float
    evidence_factor: float

@dataclass(frozen=True)
class CandidateAnalysis:
    total_candidates: int
    available_candidates: int
    comparable_candidates: int
    signals: tuple[QuestionSignal, ...]
    warnings: tuple[str, ...]

    @property
    def ranked_questions(self) -> tuple[QuestionSignal, ...]:
        return tuple(s for s in self.signals if s.eligible and s.score > 0)


def _entropy(counts: Mapping[str, int]) -> float:
    n = sum(counts.values())
    if n == 0 or len(counts) < 2:
        return 0.0
    return -sum((v/n) * log(v/n) for v in counts.values() if v) / log(len(counts))


def _bucket_price(value: Decimal, boundaries: tuple[Decimal, ...]) -> str:
    return str(sum(value > bound for bound in boundaries))


def analyze_candidates(batch: CandidateBatch, known_requirements: Mapping[str, object] | None = None,
                       *, budget_boundaries: tuple[Decimal, ...] = (Decimal('1000'), Decimal('2000'), Decimal('3000')),
                       min_candidates: int = 2) -> CandidateAnalysis:
    """Analyze available SKUs only; no action selection, filtering or recommendation.

    Categorical differentiation = normalized Shannon entropy among *known* values.
    Score = differentiation * evidence-adjusted coverage * 100, rounded to 2dp.
    Inferred attributes count at half weight. Budget uses explicit price bands,
    not an inferred customer budget. Unknown availability is excluded, not promised.
    """
    if min_candidates < 2:
        raise ValueError('min_candidates must be at least 2')
    if any(not isinstance(b, Decimal) or not b.is_finite() or b < 0 for b in budget_boundaries):
        raise ValueError('budget boundaries must be finite nonnegative Decimals')
    if tuple(sorted(set(budget_boundaries))) != budget_boundaries:
        raise ValueError('budget boundaries must be strictly increasing')
    requirements = known_requirements or {}
    available = tuple(c for c in batch.candidates if c.availability == Availability.AVAILABLE)
    warnings = list(batch.warnings)
    if not available:
        warnings.append('NO_CONFIRMED_AVAILABLE_CANDIDATES')
    if len(available) < min_candidates:
        warnings.append('INSUFFICIENT_CANDIDATES_FOR_DIFFERENTIATION')
    if len(available) != len(batch.candidates):
        warnings.append('UNKNOWN_OR_UNAVAILABLE_EXCLUDED')
    signals = []
    for target in FIELDS:
        known = requirements.get(target) is not None and requirements.get(target) != ''
        # A previously declined question is ineligible, but not treated as answered.
        declined = target in (requirements.get('_declined_targets') or ())
        counts: dict[str, int] = {}
        verified = inferred = observed = 0
        for c in available:
            if target == 'budget':
                if c.price is None:
                    continue
                value = _bucket_price(c.price, budget_boundaries)
                evidence_status = EvidenceStatus.VERIFIED  # Source-system price, not inferred
            else:
                raw = getattr(c, target)
                if not raw:
                    continue
                ev = c.attributes[target]
                evidence_status = ev.status
                # Materials are a set of potentially overlapping labels; using a
                # stable composite signature avoids double counting one SKU.
                if target == 'materials':
                    value = '|'.join(sorted({v.strip().casefold() for v in raw if v.strip()}))
                    if not value:
                        continue
                else:
                    value = str(raw).strip().casefold()
                    if not value:
                        continue
            counts[value] = counts.get(value, 0) + 1
            observed += 1
            if evidence_status == EvidenceStatus.VERIFIED:
                verified += 1
            elif evidence_status == EvidenceStatus.INFERRED:
                inferred += 1
        differentiation = _entropy(counts)
        evidence_factor = ((verified + 0.5 * inferred) / len(available)) if available else 0.0
        eligible = not known and not declined and len(available) >= min_candidates and observed >= 2
        score = round(100 * differentiation * evidence_factor, 2) if eligible else 0.0
        if known:
            reason = 'ALREADY_ANSWERED'
        elif declined:
            reason = 'CUSTOMER_DECLINED'
        elif len(available) < min_candidates:
            reason = 'INSUFFICIENT_CANDIDATES'
        elif observed < 2:
            reason = 'INSUFFICIENT_ATTRIBUTE_DATA'
        elif len(counts) < 2:
            reason = 'NO_CATALOG_DIFFERENTIATION'
        elif evidence_factor < 0.5:
            reason = 'LOW_EVIDENCE_COVERAGE'
        else:
            reason = 'DIFFERENTIATES_CANDIDATES'
        signals.append(QuestionSignal(target, score, eligible, reason, len(available), observed,
                                      verified, inferred, len(counts), round(differentiation, 4),
                                      round(evidence_factor, 4)))
    signals.sort(key=lambda s: (-s.score, FIELDS.index(s.target)))
    return CandidateAnalysis(len(batch.candidates), len(available), len(available), tuple(signals), tuple(warnings))
