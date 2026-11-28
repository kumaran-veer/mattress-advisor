"""Validate LLM delivery semantics; Python performs relative calendar arithmetic."""
from __future__ import annotations
from datetime import date, timedelta
from typing import Any

WEEKDAYS = {'MONDAY': 0, 'TUESDAY': 1, 'WEDNESDAY': 2, 'THURSDAY': 3,
            'FRIDAY': 4, 'SATURDAY': 5, 'SUNDAY': 6}


def _relative_date(relative: dict[str, Any], reference_date: date) -> date:
    if not isinstance(relative, dict) or relative.get('anchor') != 'REFERENCE_DATE':
        raise ValueError('invalid relative-date anchor')
    operation = relative.get('operation')
    if operation in ('ADD_DAYS', 'ADD_WEEKS'):
        amount = relative.get('value')
        if type(amount) is not int or not 0 <= amount <= 366:
            raise ValueError('invalid offset')
        days = amount * (7 if operation == 'ADD_WEEKS' else 1)
        if days > 366:
            raise ValueError('offset out of range')
        return reference_date + timedelta(days=days)
    if operation == 'NEXT_WEEKDAY':
        weekday = WEEKDAYS.get(relative.get('weekday'))
        if weekday is None:
            raise ValueError('invalid weekday')
        delta = (weekday - reference_date.weekday()) % 7 or 7
        return reference_date + timedelta(days=delta)
    raise ValueError('unsupported relative operation')


def validate_interpretation(message: str, patch: dict[str, Any], reference_date: date) -> dict[str, Any]:
    result = dict(patch)
    delivery = result.pop('delivery', None)
    if not delivery:
        return result  # legacy date resolver remains available
    expression = (delivery.get('expression') or '').strip()
    kind = delivery.get('constraint_type')
    result['delivery_date_expression'] = expression

    def reject(reason: str) -> dict[str, Any]:
        result['delivery_date_resolution'] = {
            'status': 'AMBIGUOUS', 'expression': expression, 'resolved_date': None,
            'constraint_type': 'AMBIGUOUS', 'clarification_question': reason,
        }
        result['requested_delivery_date'] = None
        return result

    if not expression or expression.casefold() not in message.casefold():
        return reject('Could you clarify your delivery date?')
    if kind == 'AMBIGUOUS':
        return reject(delivery.get('clarification_question') or 'Which delivery date did you mean?')
    if kind not in ('EXACT', 'LATEST_ACCEPTABLE', 'WINDOW'):
        return reject('Which delivery date did you mean?')
    try:
        if kind == 'WINDOW':
            if delivery.get('relative'):
                raise ValueError('relative windows require separate start/end operations')
            start = date.fromisoformat(delivery['start_date'])
            end = date.fromisoformat(delivery['end_date'])
            if start < reference_date or end < start:
                raise ValueError('invalid window')
            result['delivery_window'] = {'start_date': start.isoformat(), 'end_date': end.isoformat(), 'flexibility': 'any_date'}
            result['requested_delivery_date'] = None
            result['delivery_date_resolution'] = {'status': 'WINDOW', 'expression': expression, 'start_date': start.isoformat(), 'end_date': end.isoformat(), 'constraint_type': kind}
        else:
            relative = delivery.get('relative')
            if relative:
                target = _relative_date(relative, reference_date)
                # Do not trust a conflicting LLM-computed date.
                if delivery.get('date') and date.fromisoformat(delivery['date']) != target:
                    raise ValueError('LLM date conflicts with deterministic arithmetic')
            else:
                if not delivery.get('date'):
                    raise ValueError('missing absolute date')
                target = date.fromisoformat(delivery['date'])
                # Relative wording must be expressed as an operation, not an LLM-calculated date.
                if delivery.get('is_relative'):
                    raise ValueError('relative expression without operation')
            if target < reference_date:
                raise ValueError('past date')
            result['requested_delivery_date'] = target.isoformat()
            result['delivery_date_resolution'] = {
                'status': 'RESOLVED', 'expression': expression, 'resolved_date': target.isoformat(),
                'constraint_type': kind, 'resolution_source': 'DETERMINISTIC_RELATIVE' if relative else 'VALIDATED_ABSOLUTE',
            }
    except (ValueError, KeyError, TypeError, OverflowError):
        return reject('Could you clarify the delivery date you want?')
    return result
