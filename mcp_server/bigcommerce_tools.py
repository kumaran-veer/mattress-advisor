"""BigCommerce MCP tool implementations. No network calls at import time."""
from __future__ import annotations
from dataclasses import asdict
from decimal import Decimal
from enum import Enum
from typing import Any
from agent.bigcommerce_catalog import BigCommerceCatalogAdapter
from agent.catalog_attribute_quality import analyze


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    return value


def search_products_data(size: str, postal_code: str, budget: float | None = None,
                         adapter: BigCommerceCatalogAdapter | None = None) -> dict:
    adapter = adapter or BigCommerceCatalogAdapter()
    batch = adapter.candidates(size=size, postal_code=postal_code, budget=budget)
    # Preserve all catalog attributes alongside the existing candidate contract.
    # One lookup per distinct product; no PDF enrichment or invented values.
    product_evidence = {}
    for candidate in batch.candidates:
        pid = candidate.product_id
        if pid not in product_evidence:
            cached = getattr(adapter, "product_evidence", {})
            product_evidence[pid] = cached[pid] if pid in cached else analyze(adapter.fetch_custom_fields(int(pid)))
    return {
        "product_evidence": product_evidence,
        "source": "BIGCOMMERCE", "size": batch.requested_size,
        "postal_code": batch.requested_postal_code,
        "retrieved_at": batch.retrieved_at,
        "count": len(batch.candidates),
        "candidates": [_jsonable(asdict(c)) for c in batch.candidates],
        "warnings": list(batch.warnings),
        "delivery_promise_verified": False,
        "note": "Catalog stock is not a delivery promise. Use check_fulfillment_feasibility for delivery validation.",
    }


def product_details_data(product_id: int, adapter: BigCommerceCatalogAdapter | None = None) -> dict:
    if product_id <= 0:
        raise ValueError("product_id must be positive")
    adapter = adapter or BigCommerceCatalogAdapter()
    data = adapter.transport(f"/catalog/products/{product_id}", {})
    if not isinstance(data.get("data"), dict):
        raise ValueError("Unexpected product detail response")
    fields = adapter.fetch_custom_fields(product_id)
    return {"source": "BIGCOMMERCE", "product": data["data"],
            "custom_fields": fields, "attribute_quality": analyze(fields)}


def product_variants_data(product_id: int, adapter: BigCommerceCatalogAdapter | None = None) -> dict:
    if product_id <= 0:
        raise ValueError("product_id must be positive")
    adapter = adapter or BigCommerceCatalogAdapter()
    variants = adapter.fetch_variants(product_id)
    return {"source": "BIGCOMMERCE", "product_id": product_id,
            "count": len(variants), "variants": variants}
