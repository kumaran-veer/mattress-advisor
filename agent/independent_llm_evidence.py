"""E.3.3c.1: independent vs score-assisted LLM evidence (no graph changes)."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
import json
import os
from typing import Any
from agent.catalog_candidate_contract import CandidateBatch, Availability, EvidenceStatus
from agent.shared_decision_context import SharedDecisionContext
from agent.action_eligibility import derive_action_eligibility
from agent.parallel_decision import (ParallelDecision, SHADOW_SYSTEM_PROMPT,
    allowed_actions, valid_question_targets, validate_parallel_decision)


class EvidenceMode(str, Enum):
    INDEPENDENT = "INDEPENDENT"
    ASSISTED = "ASSISTED"


ATTRIBUTES = ("firmness", "construction", "cooling", "materials")


def _value(candidate, attr):
    v = getattr(candidate, attr)
    if not v:
        return None
    if attr == "materials":
        return tuple(sorted({x.strip().casefold() for x in v if x.strip()})) or None
    return str(v).strip().casefold() or None


def _bucket_price(value: Decimal):
    # Fixed, published bands avoid leaking exact individual product prices.
    bands = (Decimal('1000'), Decimal('2000'), Decimal('3000'))
    return ("under_1000", "1000_to_2000", "2000_to_3000", "over_3000")[sum(value > x for x in bands)]


def summarize_catalog_evidence(batch: CandidateBatch) -> dict[str, Any]:
    """Aggregate AVAILABLE size-level SKUs, with explicit missing/inferred evidence.

    Never sends SKU, product ID, name, exact price, or source-system details to LLM.
    """
    available = [c for c in batch.candidates if c.availability == Availability.AVAILABLE]
    attrs = {}
    for attr in ATTRIBUTES:
        counts = Counter()
        status = Counter()
        for c in available:
            v = _value(c, attr)
            ev = c.attributes.get(attr)
            if v is None:
                status['missing'] += 1
                continue
            label = ev.status.value.lower() if ev else 'missing'
            status[label] += 1
            if attr == 'materials':
                # Materials are overlapping; each product contributes at most once per label.
                for material in v:
                    counts[material] += 1
            else:
                counts[v] += 1
        attrs[attr] = {
            'value_counts': dict(sorted(counts.items())),
            'evidence_counts': {k: status[k] for k in ('verified', 'inferred', 'missing')},
            'counting_unit': 'available_size_level_skus',
            'multi_label': attr == 'materials',
        }
    prices = Counter(_bucket_price(c.price) for c in available if c.price is not None)
    return {
        'candidate_count': len(batch.candidates),
        'available_count': len(available),
        'unavailable_count': sum(c.availability == Availability.UNAVAILABLE for c in batch.candidates),
        'unknown_availability_count': sum(c.availability == Availability.UNKNOWN for c in batch.candidates),
        'attributes': attrs,
        'price_bands_usd': dict(sorted(prices.items())) if all(c.currency == 'USD' for c in available) else {},
        'price_known_count': sum(c.price is not None for c in available),
        'price_currency_mixed_or_non_usd': any(c.currency != 'USD' for c in available),
        'price_band_definition': 'under_1000: <=1000; 1000_to_2000: >1000 <=2000; 2000_to_3000: >2000 <=3000; over_3000: >3000',
        'catalog_warnings': list(batch.warnings),
        'notes': [
            'Counts describe AVAILABLE size-level SKUs, not customer preference probabilities.',
            'Missing and inferred attributes must not be treated as verified.',
            'Materials are multi-label; their counts need not sum to available_count.',
            'Product-level compatibility with sleep position or pain is not established by this summary.',
        ],
    }


def build_llm_evidence_packet(context: SharedDecisionContext, batch: CandidateBatch | None,
                              mode: EvidenceMode | str) -> dict[str, Any]:
    """Build separate independent and assisted payloads from a single neutral context.

    Reject stale/mismatched batches rather than comparing the wrong customer catalog.
    """
    mode = EvidenceMode(mode)
    if (batch is None) != (not context.catalog_evidence_present):
        raise ValueError('catalog_presence_mismatch')
    if batch is not None:
        if batch.requested_size != context.requirements.get('size') or batch.requested_postal_code != context.requirements.get('postal_code'):
            raise ValueError('catalog_request_mismatch')
        if len(batch.candidates) != context.total_candidates:
            raise ValueError('catalog_candidate_count_mismatch')
        if sum(c.availability == Availability.AVAILABLE for c in batch.candidates) != context.available_candidates:
            raise ValueError('catalog_availability_count_mismatch')
    shared = context.as_payload()
    # The independent model MUST NOT see any score-derived fields or ranking.
    shared.pop('question_evidence', None)
    shared.pop('candidate_warnings', None)
    shared['permitted_actions'] = sorted(allowed_actions(context))
    # Same non-ranking execution eligibility in both LLM modes.
    shared['action_eligibility'] = derive_action_eligibility(context).as_payload()
    # Eligible question targets in E.3.3b are partly score-derived, so do not pass
    # them in independent mode. Derive non-ranking candidates from raw attributes.
    shared['catalog_evidence'] = summarize_catalog_evidence(batch) if batch else None
    shared['mode'] = mode.value
    if mode == EvidenceMode.ASSISTED:
        shared['question_evidence'] = context.as_payload()['question_evidence']
        shared['eligible_question_targets'] = sorted(valid_question_targets(context))
        shared['score_notice'] = 'Heuristic differentiation score; not probability or a directive.'
    else:
        shared['eligible_question_targets'] = sorted(
            {t for t in context.missing_catalog_requirements if t not in context.declined_targets}
            | {t for t, a in (shared['catalog_evidence'] or {}).get('attributes', {}).items()
               if sum(a['value_counts'].values()) > 0 and t not in context.declined_targets
               and context.requirements.get(t) in (None, '')}
            | ({'budget'} if batch is not None and shared['catalog_evidence']['price_known_count'] > 0
               and context.requirements.get('budget') in (None, '') and 'budget' not in context.declined_targets else set())
        )
    return shared


INDEPENDENT_PROMPT = """You are the INDEPENDENT shadow Decision Agent. Choose the next
customer interaction from customer intent, known requirements, and aggregate
catalog evidence. No deterministic ranking is provided. Reason independently.
Consider attribute distributions, missing/verified/inferred evidence, and whether
asking a question is worth another turn. Do not infer customer needs solely from
catalog entropy. Never fabricate product suitability or delivery availability.
Honor browse, education, declined and answered questions. Mandatory size and ZIP
apply only before catalog lookup. Return concise rationale, not chain of thought.
"""
ASSISTED_PROMPT = """You are the ASSISTED shadow Decision Agent. Choose independently
using customer context and aggregate catalog evidence. You additionally receive
E.3.2 heuristic question scores. Treat them as optional evidence, not a mandate.
You may disagree with the ranking. Never treat scores as probabilities. Honor
customer intent, catalog prerequisites, answered/declined questions, and missing
evidence. Return concise rationale, not chain of thought.
"""


def llm_decision_from_evidence(context: SharedDecisionContext, batch: CandidateBatch | None,
                               mode: EvidenceMode | str, *, client: Any | None = None,
                               model: str | None = None) -> ParallelDecision:
    """Structured LLM proposal; caller must validate before using. Never executes."""
    from pydantic import BaseModel, ConfigDict, Field
    class Proposal(BaseModel):
        model_config = ConfigDict(extra='forbid')
        action: str
        question_target: str | None
        rationale: str = Field(min_length=1, max_length=400)
        ready_for_recommendation: bool
    mode = EvidenceMode(mode)
    packet = build_llm_evidence_packet(context, batch, mode)
    if client is None:
        from openai import OpenAI
        client = OpenAI(timeout=20, max_retries=0)
    response = client.beta.chat.completions.parse(
        model=model or os.getenv('MATTRESS_SHADOW_MODEL', 'gpt-4o-mini'),
        temperature=0,
        response_format=Proposal,
        messages=[{'role':'system', 'content': INDEPENDENT_PROMPT if mode == EvidenceMode.INDEPENDENT else ASSISTED_PROMPT},
                  {'role':'user', 'content': json.dumps(packet, ensure_ascii=False, allow_nan=False)}],
    )
    message = response.choices[0].message
    if getattr(message, 'refusal', None):
        raise ValueError('model_refusal')
    if message.parsed is None:
        raise ValueError('empty_structured_proposal')
    proposal = Proposal.model_validate(message.parsed)
    return ParallelDecision(proposal.action, proposal.question_target,
                            proposal.rationale, proposal.ready_for_recommendation)


@dataclass(frozen=True)
class ModeResult:
    mode: EvidenceMode
    decision: ParallelDecision | None
    violations: tuple[str, ...]
    status: str
    error_type: str | None


def evaluate_llm_modes(context: SharedDecisionContext, batch: CandidateBatch | None,
                       *, independent_proposer=None, assisted_proposer=None,
                       enable_live: bool = False) -> tuple[ModeResult, ModeResult]:
    """Shadow-only comparison. Isolate model failures; never execute proposals."""
    results = []
    for mode, proposer in ((EvidenceMode.INDEPENDENT, independent_proposer),
                           (EvidenceMode.ASSISTED, assisted_proposer)):
        if proposer is None and not enable_live:
            results.append(ModeResult(mode, None, (), 'DISABLED', None))
            continue
        try:
            # Validate evidence boundary even when using an injected test proposer.
            packet = build_llm_evidence_packet(context, batch, mode)
            decision = proposer(packet) if proposer else llm_decision_from_evidence(context, batch, mode)
            if not isinstance(decision, ParallelDecision):
                raise TypeError('proposer_must_return_ParallelDecision')
            violations = validate_parallel_decision(decision, context)
            results.append(ModeResult(mode, decision, violations,
                                      'INVALID' if violations else 'VALID', None))
        except Exception as exc:
            results.append(ModeResult(mode, None, (), 'ERROR', type(exc).__name__))
    return tuple(results)
