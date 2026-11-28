"""Evidence-grounded recommendation preparation; never authorizes SHOW_RECOMMENDATIONS.

ATP is authoritative for fulfillment. Catalog is authoritative for SKU and price.
LLM evidence requests, when added, must be restricted to eligible SKUs and allowlisted topics.
"""
from __future__ import annotations
from decimal import Decimal, InvalidOperation
from typing import Any

ALLOWED_TOPICS = frozenset({'firmness','pressure_relief','motion_isolation','cooling','support','edge_support','materials','construction'})


def _budget(requirements: dict) -> Decimal | None:
    value = requirements.get('budget')
    if isinstance(value, dict):
        value = value.get('max', value.get('amount'))
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
        return number if number.is_finite() and number >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def evaluate_candidates(candidates: list[dict], atp_results: dict, requirements: dict, *, atp_status: str) -> dict:
    """Fail closed: incomplete ATP cannot establish eligibility. No suitability hallucinations."""
    budget = _budget(requirements)
    size = str(requirements.get('size') or '').strip().lower()
    deadline = requirements.get('requested_delivery_date')
    entries = []
    for candidate in candidates:
        sku = str(candidate.get('sku') or '')
        reasons = []
        price = candidate.get('price')
        try:
            amount = Decimal(str(price)) if price is not None and not isinstance(price, bool) else None
            if amount is None or not amount.is_finite() or amount < 0:
                reasons.append('PRICE_UNKNOWN')
            elif budget is not None and amount > budget:
                reasons.append('OVER_BUDGET')
        except (InvalidOperation, ValueError):
            reasons.append('PRICE_INVALID')
        if not sku:
            reasons.append('SKU_MISSING')
        if size and str(candidate.get('size') or '').lower() != size:
            reasons.append('SIZE_MISMATCH')
        atp = atp_results.get(sku, {}) if isinstance(atp_results, dict) else {}
        if atp_status != 'VERIFIED' or atp.get('sku') != sku:
            reasons.append('ATP_NOT_VERIFIED')
        elif atp.get('status') != 'AVAILABLE':
            reasons.append('ATP_NOT_AVAILABLE_BY_DEADLINE')
        elif deadline and atp.get('requested_delivery_date') != deadline:
            reasons.append('ATP_DATE_MISMATCH')
        if not deadline:
            reasons.append('DELIVERY_DATE_NOT_RESOLVED')
        evidence = {k: candidate.get(k) for k in ('firmness','construction','cooling','materials') if candidate.get(k) not in (None, '', [], {})}
        entries.append({'sku':sku,'product_id':candidate.get('product_id'),'name':candidate.get('name'),
                        'price':str(price) if price is not None else None,'currency':candidate.get('currency'),
                        'eligible':not reasons,'exclusion_reasons':reasons,'catalog_attributes':evidence,
                        'atp_status':atp.get('status','UNKNOWN')})
    eligible = [x for x in entries if x['eligible']]
    return {'status':'ELIGIBLE_CANDIDATES' if eligible else 'NO_VERIFIED_ELIGIBLE_CANDIDATES',
            'eligible_skus':[x['sku'] for x in eligible], 'candidates':entries,
            'suitability_assessed':False, 'recommendations_authorized':False,
            'note':'Eligibility is not suitability. No ranking or recommendation has been authorized.'}


def validate_evidence_plan(proposal: Any, eligibility: dict, *, max_topics: int = 3, max_skus: int = 3) -> dict:
    """Constrain a future LLM-proposed retrieval plan; never accept tool names or arbitrary queries."""
    if not isinstance(proposal, dict):
        return {'topics':[], 'skus':[], 'accepted':False, 'reason':'INVALID_PLAN'}
    topics = proposal.get('topics')
    skus = proposal.get('skus')
    if not isinstance(topics,list) or not isinstance(skus,list):
        return {'topics':[], 'skus':[], 'accepted':False, 'reason':'INVALID_PLAN'}
    if len(topics)>max_topics or len(skus)>max_skus or not topics or not skus:
        return {'topics':[], 'skus':[], 'accepted':False, 'reason':'PLAN_LIMIT'}
    allowed = set(eligibility.get('eligible_skus', []))
    if any(not isinstance(t,str) or t not in ALLOWED_TOPICS for t in topics) or any(not isinstance(s,str) or s not in allowed for s in skus):
        return {'topics':[], 'skus':[], 'accepted':False, 'reason':'UNAUTHORIZED_SCOPE'}
    if len(set(topics)) != len(topics) or len(set(skus)) != len(skus):
        return {'topics':[], 'skus':[], 'accepted':False, 'reason':'DUPLICATE_ITEMS'}
    return {'topics':topics,'skus':skus,'accepted':True,'reason':None}
