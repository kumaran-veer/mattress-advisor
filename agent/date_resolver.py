"""Conservative, deterministic US-English delivery-date resolver.

Never silently guesses an ambiguous date. Pass one reference_date per request.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Literal
from pydantic import BaseModel, Field


class DateResolution(BaseModel):
    status: Literal['RESOLVED', 'WINDOW', 'AMBIGUOUS', 'INVALID', 'UNSUPPORTED']
    expression: str
    resolved_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    candidate_dates: list[date] = Field(default_factory=list)
    clarification_question: str | None = None


_NUM_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12}
_WEEKDAYS = {name.lower(): i for i, name in enumerate(calendar.day_name)}
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
_MONTH_PATTERN = '|'.join(sorted(map(re.escape, _MONTHS), key=len, reverse=True))


def _fmt(d: date) -> str:
    return f'{d.strftime("%A, %B")} {d.day}, {d.year}'


def _ambiguous(expression: str, question: str, candidates: list[date] | None = None) -> DateResolution:
    return DateResolution(status='AMBIGUOUS', expression=expression,
                          candidate_dates=candidates or [], clarification_question=question)


def _resolved(expression: str, target: date, today: date) -> DateResolution:
    if target < today:
        return DateResolution(status='INVALID', expression=expression,
                              clarification_question=f'{_fmt(target)} is in the past. What future delivery date would you like?')
    return DateResolution(status='RESOLVED', expression=expression, resolved_date=target)


def resolve_delivery_date(expression: str, reference_date: date) -> DateResolution:
    """Resolve supported date phrases, otherwise request clarification.

    No date library or LLM is allowed to guess the user's intent.
    'next <weekday>' is intentionally ambiguous, even if commonly understood.
    """
    raw = expression.strip()
    s = re.sub(r'\s+', ' ', raw.lower().strip(' .,!'))
    if not s:
        return DateResolution(status='UNSUPPORTED', expression=raw,
                              clarification_question='What delivery date would you like?')
    # Explicit flexibility: 'any day next week' means a calendar-week window.
    # Week definition: Monday through Sunday. Never pick a date arbitrarily.
    if re.fullmatch(r'(?:any day|anytime|any time|whenever) (?:during )?next week(?: is (?:fine|good|okay|ok)(?: for me)?)?', s):
        monday = reference_date + timedelta(days=7 - reference_date.weekday())
        return DateResolution(status='WINDOW', expression=raw,
                              start_date=monday, end_date=monday + timedelta(days=6))
    # Relative calendar windows: week starts Monday, ends Sunday.
    # A window is a constraint on delivery, NOT a confirmed promise.
    if s in ('next week', 'sometime next week', 'during next week'):
        monday = reference_date + timedelta(days=7 - reference_date.weekday())
        return DateResolution(status='WINDOW', expression=raw,
                              start_date=monday, end_date=monday + timedelta(days=6))
    if s in ('this weekend', 'over the weekend'):
        saturday = reference_date + timedelta(days=(5 - reference_date.weekday()) % 7)
        return DateResolution(status='WINDOW', expression=raw,
                              start_date=saturday, end_date=saturday + timedelta(days=1))
    m = re.fullmatch(r'(?:within|in the next) (\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) days?', s)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS[m.group(1)]
        if n == 0:
            return DateResolution(status='INVALID', expression=raw,
                                  clarification_question='What delivery date would work for you?')
        return DateResolution(status='WINDOW', expression=raw,
                              start_date=reference_date, end_date=reference_date + timedelta(days=n))
    if s == 'today':
        return _resolved(raw, reference_date, reference_date)
    if s == 'tomorrow':
        return _resolved(raw, reference_date + timedelta(days=1), reference_date)
    if s == 'yesterday':
        return _resolved(raw, reference_date - timedelta(days=1), reference_date)

    m = re.fullmatch(r'in (\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (day|days|week|weeks)', s)
    if m:
        days = (int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS[m.group(1)]) * (7 if m.group(2).startswith('week') else 1)
        return _resolved(raw, reference_date + timedelta(days=days), reference_date)

    m = re.fullmatch(r'(this|next) (' + '|'.join(_WEEKDAYS) + r')', s)
    if m:
        modifier, day = m.groups()
        offset = (_WEEKDAYS[day] - reference_date.weekday()) % 7
        first = reference_date + timedelta(days=offset)
        if modifier == 'next':
            second = first + timedelta(days=7)
            return _ambiguous(raw, f'Did you mean {_fmt(first)} or {_fmt(second)}?', [first, second])
        # 'this Friday' can refer to today or the coming Friday, but not last Friday.
        return _resolved(raw, first, reference_date)

    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m:
        try:
            return _resolved(raw, date(*map(int, m.groups())), reference_date)
        except ValueError:
            return DateResolution(status='INVALID', expression=raw,
                                  clarification_question=f'"{raw}" is not a valid calendar date. Which date did you mean?')

    # Month-name expressions: "October 26th", "Oct 26, 2027".
    m = re.fullmatch(rf'({_MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?', s)
    if m:
        month_name, day_text, year_text = m.groups()
        month, day = _MONTHS[month_name], int(day_text)
        year = int(year_text) if year_text else reference_date.year
        try:
            target = date(year, month, day)
        except ValueError:
            return DateResolution(status='INVALID', expression=raw,
                                  clarification_question=f'"{raw}" is not a valid calendar date. Which date did you mean?')
        if not year_text and target < reference_date:
            try:
                next_year = date(reference_date.year + 1, month, day)
            except ValueError:
                next_year = None
            suggestion = f'Did you mean {_fmt(next_year)}, or another date?' if next_year else 'Which year and date did you mean?'
            return _ambiguous(raw, f'{_fmt(target)} has passed. {suggestion}', [next_year] if next_year else [])
        return _resolved(raw, target, reference_date)

    # Deliberately do not guess for "Friday", numeric US/EU dates,
    # "two weeks from Thursday", etc. Extend with explicit tested rules later.
    return DateResolution(status='UNSUPPORTED', expression=raw,
                          clarification_question=f'What exact delivery date did you mean by "{raw}"?')
