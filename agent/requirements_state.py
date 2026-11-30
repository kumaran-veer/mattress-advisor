"""Pure state transition for customer requirements. No LLM or ATP calls.

A patch contains only facts stated on the current turn. Missing keys do not clear state.
For preference removals/corrections, supply explicit preference_operations; do not
infer a deletion from an absent preference. The extractor does not yet emit these.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import date
from typing import Any

OBJECTIVE = ('size', 'budget', 'postal_code', 'sleep_position', 'partner', 'brand_choice')


def _identity(p: dict[str, Any]) -> tuple[str, str]:
    return (str(p.get('attribute') or ''), str(p.get('raw_attribute') if not p.get('attribute') else ''))


def merge_requirements(
    previous: dict[str, Any] | None,
    patch: dict[str, Any],
    *,
    reference_date: date,
) -> dict[str, Any]:
    """Return a NEW state. Caller persists it via LangGraph checkpointing.

    atp_cache is cleared on changes to delivery location/date or size (candidate
    SKUs may change). Other candidate changes must invalidate ATP at the caller.
    """
    from .date_resolver import resolve_delivery_date

    state = deepcopy(previous or {})
    state.setdefault('preferences', [])
    before = {k: deepcopy(state.get(k)) for k in ('postal_code', 'requested_delivery_date', 'size')}

    for key in OBJECTIVE:
        if key in patch:
            state[key] = patch[key]

    # Preference updates are keyed by canonical attribute, allowing corrections.
    # Unmapped preferences are keyed by their raw attribute. No automatic deletions.
    for pref in patch.get('preferences') or []:
        ident = _identity(pref)
        state['preferences'] = [p for p in state['preferences'] if _identity(p) != ident]
        state['preferences'].append(deepcopy(pref))

    # Explicit, caller-supplied removals; never infer from missing patch fields.
    for op in patch.get('preference_operations') or []:
        if op.get('operation') == 'remove':
            attribute = op.get('attribute')
            raw = op.get('raw_attribute')
            state['preferences'] = [p for p in state['preferences'] if not (
                p.get('attribute') == attribute and (attribute is not None or p.get('raw_attribute') == raw)
            )]

    # Fixture/integration callers may supply an already normalized ISO date.
    # The production extractor normally supplies delivery_date_expression instead.
    if 'requested_delivery_date' in patch and 'delivery_date_expression' not in patch:
        state['requested_delivery_date'] = patch['requested_delivery_date']
        state.pop('delivery_window', None)
        state.pop('delivery_date_resolution', None)
    if 'delivery_date_expression' in patch and 'delivery_date_resolution' in patch:
        state['delivery_date_expression'] = patch['delivery_date_expression']
        state['delivery_date_resolution'] = deepcopy(patch['delivery_date_resolution'])
        state['requested_delivery_date'] = patch.get('requested_delivery_date')
        state.pop('delivery_window', None)
        if patch.get('delivery_window'):
            state['delivery_window'] = deepcopy(patch['delivery_window'])
    elif 'delivery_date_expression' in patch:
        expression = patch['delivery_date_expression']
        state['delivery_date_expression'] = expression
        state.pop('delivery_window', None)
        state['requested_delivery_date'] = None
        if expression:
            resolution = resolve_delivery_date(expression, reference_date)
            state['delivery_date_resolution'] = resolution.model_dump(mode='json')
            if resolution.status == 'RESOLVED':
                state['requested_delivery_date'] = resolution.resolved_date.isoformat()
            elif resolution.status == 'WINDOW':
                state['delivery_window'] = {
                    'start_date': resolution.start_date.isoformat(),
                    'end_date': resolution.end_date.isoformat(),
                    'flexibility': 'any_date',
                }
        else:
            state.pop('delivery_date_resolution', None)

    # Clarifications are fresh for the latest turn, not an ever-growing list.
    state['clarification_needed'] = list(dict.fromkeys(patch.get('clarification_needed') or []))
    resolution = state.get('delivery_date_resolution') or {}
    if resolution.get('status') in ('AMBIGUOUS', 'INVALID', 'UNSUPPORTED'):
        q = resolution.get('clarification_question')
        if q and q not in state['clarification_needed']:
            state['clarification_needed'].append(q)

    if any(state.get(k) != v for k, v in before.items()) or 'delivery_window' in state and previous and state.get('delivery_window') != previous.get('delivery_window'):
        state['atp_cache'] = {}
        state['atp_results_stale'] = True

    return state
