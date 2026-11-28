from datetime import date
import pytest
from mcp_server.atp_service import (
    Item,
    ATPToolError,
    validate_request,
    validate_response,
)

ITEMS = [Item(sku="2-02540M", quantity=1), Item(sku="4-02541MSP", quantity=1)]
D = date(2026, 11, 11)

def line(sku, status, reason, qty, available, earliest):
    return dict(sku=sku, status=status, reason_code=reason,
                promise_source="SIMULATED_ATP", available_quantity=available,
                requested_quantity=qty, earliest_delivery_date=earliest,
                requested_delivery_date="2026-11-11")

def test_available_and_later():
    raw = dict(status="SUCCESS", reason_code=None, results=[
        line("2-02540M", "AVAILABLE", "REQUESTED_DATE_FEASIBLE", 1, 3, "2026-11-06"),
        line("4-02541MSP", "LATER_AVAILABLE", "DELIVERY_DATE_NOT_MET", 1, 999, "2026-11-14"),
    ])
    assert validate_response(raw, ITEMS, D)["results"][1]["status"] == "LATER_AVAILABLE"

def test_unknown_zip3():
    raw = dict(status="INVALID_REQUEST", reason_code="POSTAL_CODE_NOT_FOUND", results=[])
    assert validate_response(raw, ITEMS, D)["results"] == []

def test_sku_not_found_and_out_of_stock():
    items = [Item(sku="A-02540M", quantity=1), ITEMS[1]]
    raw = dict(status="SUCCESS", reason_code=None, results=[
        line("A-02540M", "UNKNOWN", "SKU_NOT_FOUND", 1, None, None),
        line("4-02541MSP", "UNAVAILABLE", "INSUFFICIENT_INVENTORY", 1, 0, None),
    ])
    assert validate_response(raw, items, D)["results"][0]["available_quantity"] is None

def test_rejects_bad_dates_and_zip():
    with pytest.raises(ValueError):
        validate_request([{"sku":"X","quantity":1}], "77A79", "2026-11-11")
    with pytest.raises(ValueError):
        validate_request([{"sku":"X","quantity":1}], "77479", "11/11/2026")

def test_rejects_missing_sku_result():
    raw = dict(status="SUCCESS", reason_code=None, results=[
        line("2-02540M", "AVAILABLE", "REQUESTED_DATE_FEASIBLE", 1, 3, "2026-11-06")
    ])
    with pytest.raises(ATPToolError):
        validate_response(raw, ITEMS, D)

def test_rejects_inconsistent_status_date():
    raw = dict(status="SUCCESS", reason_code=None, results=[
        line("2-02540M", "AVAILABLE", "REQUESTED_DATE_FEASIBLE", 1, 3, "2026-11-14"),
        line("4-02541MSP", "LATER_AVAILABLE", "DELIVERY_DATE_NOT_MET", 1, 999, "2026-11-14"),
    ])
    with pytest.raises(ATPToolError):
        validate_response(raw, ITEMS, D)
