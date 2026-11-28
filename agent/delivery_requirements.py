"""Optional integration helper: enrich extracted patch with validated date resolution."""
from __future__ import annotations
from datetime import date
from typing import Any
from .date_resolver import resolve_delivery_date
from .requirements_extractor import extract_requirements


async def extract_and_resolve(customer_message: str, reference_date: date) -> dict[str, Any]:
    patch = await extract_requirements(customer_message)
    expression = patch.get('delivery_date_expression')
    if expression:
        resolution = resolve_delivery_date(expression, reference_date)
        patch['delivery_date_resolution'] = resolution.model_dump(mode='json')
        if resolution.status == 'RESOLVED':
            patch['requested_delivery_date'] = resolution.resolved_date.isoformat()
        elif resolution.status == 'WINDOW':
            patch['delivery_window'] = {'start_date': resolution.start_date.isoformat(), 'end_date': resolution.end_date.isoformat(), 'flexibility': 'any_date'}
            patch['requested_delivery_date'] = None
        else:
            # Explicitly clear prior date in state merger when customer revises date.
            patch['requested_delivery_date'] = None
    return patch
