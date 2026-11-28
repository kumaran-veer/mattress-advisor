"""Read-only catalog discovery via MCP; no BigCommerce API calls in the graph."""
from __future__ import annotations
import json
from agent.catalog_policy import catalog_ready, normalize_mattress_size


def lookup_key(requirements):
    if not catalog_ready(requirements):
        return None
    budget = requirements.get('budget')
    if isinstance(budget, dict):
        budget = budget.get('max') or budget.get('amount')
    return json.dumps([normalize_mattress_size(requirements['size']),
                       requirements['postal_code'], str(budget) if budget is not None else None])


def catalog_args(requirements):
    key = lookup_key(requirements)
    if key is None:
        return None
    size, postal_code, budget = json.loads(key)
    return {'size': size, 'postal_code': postal_code, 'budget': float(budget) if budget is not None else None}


def validate_catalog_response(response, requirements):
    if not isinstance(response, dict) or not isinstance(response.get('candidates'), list):
        raise ValueError('Malformed MCP catalog response')
    args = catalog_args(requirements)
    if response.get('size') != args['size'] or response.get('postal_code') != args['postal_code']:
        raise ValueError('Catalog response does not match requested size/ZIP')
    result = []
    seen = set()
    for candidate in response['candidates']:
        if not isinstance(candidate, dict) or not candidate.get('sku') or candidate.get('size') != args['size']:
            raise ValueError('Malformed catalog candidate')
        if candidate['sku'] in seen:
            raise ValueError('Duplicate catalog SKU')
        seen.add(candidate['sku'])
        result.append({**candidate, 'quantity': 1})
    return result
