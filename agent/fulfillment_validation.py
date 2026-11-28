"""Validate MCP PostgreSQL ATP evidence before using it in customer decisions."""
from __future__ import annotations
from datetime import date

STATUSES = {"AVAILABLE", "LATER_AVAILABLE", "UNAVAILABLE", "UNKNOWN"}
REASONS = {"AVAILABLE": "REQUESTED_DATE_FEASIBLE", "LATER_AVAILABLE": "DELIVERY_DATE_NOT_MET",
           "UNAVAILABLE": "INSUFFICIENT_INVENTORY", "UNKNOWN": "SKU_NOT_FOUND"}

def validate_atp_result(response: dict, requested: list[dict], requested_date: str) -> dict[str, dict]:
    if not isinstance(response, dict) or response.get("status") != "SUCCESS":
        raise ValueError("ATP did not return SUCCESS")
    lines = response.get("results")
    if not isinstance(lines, list) or len(lines) != len(requested):
        raise ValueError("ATP line count mismatch")
    expected = {item["sku"]: item["quantity"] for item in requested}
    result = {}
    for line in lines:
        if not isinstance(line, dict):
            raise ValueError("Invalid ATP line")
        sku, status = line.get("sku"), line.get("status")
        if sku not in expected or sku in result or status not in STATUSES:
            raise ValueError("ATP returned unexpected or duplicate SKU/status")
        if line.get("requested_quantity") != expected[sku] or line.get("requested_delivery_date") != requested_date:
            raise ValueError("ATP quantity/date mismatch")
        if line.get("reason_code") != REASONS[status] or line.get("promise_source") != "SIMULATED_ATP":
            raise ValueError("ATP reason/source mismatch")
        quantity, earliest = line.get("available_quantity"), line.get("earliest_delivery_date")
        if status == "UNKNOWN":
            if quantity is not None or earliest is not None:
                raise ValueError("Unknown SKU has unsupported evidence")
        elif status == "UNAVAILABLE":
            if not isinstance(quantity, int) or quantity < 0 or quantity >= expected[sku] or earliest is not None:
                raise ValueError("Unavailable SKU evidence inconsistent")
        else:
            if not isinstance(quantity, int) or quantity < expected[sku] or not isinstance(earliest, str):
                raise ValueError("Available SKU lacks inventory/delivery evidence")
            try:
                parsed = date.fromisoformat(earliest)
            except ValueError as exc:
                raise ValueError("Invalid earliest delivery date") from exc
            requested_day = date.fromisoformat(requested_date)
            if (status == "AVAILABLE" and parsed > requested_day) or (status == "LATER_AVAILABLE" and parsed <= requested_day):
                raise ValueError("ATP delivery date contradicts status")
        result[sku] = line
    return result

def build_fulfillment_summary(results: dict[str, dict]) -> dict:
    return {"confirmed_by_requested_date": [sku for sku, r in results.items() if r["status"] == "AVAILABLE"],
            "later_available": {sku: r["earliest_delivery_date"] for sku, r in results.items() if r["status"] == "LATER_AVAILABLE"},
            "unavailable": [sku for sku, r in results.items() if r["status"] == "UNAVAILABLE"],
            "unknown": [sku for sku, r in results.items() if r["status"] == "UNKNOWN"],
            "promise_source": "SIMULATED_ATP"}
