"""Validated, read-only adapter for the PostgreSQL ATP simulator."""
from __future__ import annotations

import os
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(min_length=1)
    quantity: int = Field(gt=0)


class ATPLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str
    status: Literal["AVAILABLE", "LATER_AVAILABLE", "UNAVAILABLE", "UNKNOWN"]
    reason_code: Literal[
        "REQUESTED_DATE_FEASIBLE", "DELIVERY_DATE_NOT_MET",
        "INSUFFICIENT_INVENTORY", "SKU_NOT_FOUND"
    ]
    promise_source: Literal["SIMULATED_ATP"]
    available_quantity: int | None = Field(ge=0)
    requested_quantity: int = Field(gt=0)
    earliest_delivery_date: date | None
    requested_delivery_date: date

    @model_validator(mode="after")
    def validate_consistency(self):
        expected = {
            "AVAILABLE": "REQUESTED_DATE_FEASIBLE",
            "LATER_AVAILABLE": "DELIVERY_DATE_NOT_MET",
            "UNAVAILABLE": "INSUFFICIENT_INVENTORY",
            "UNKNOWN": "SKU_NOT_FOUND",
        }
        if self.reason_code != expected[self.status]:
            raise ValueError("Inconsistent ATP status and reason_code")
        if self.status == "UNKNOWN":
            if self.available_quantity is not None or self.earliest_delivery_date is not None:
                raise ValueError("Unknown SKU must have null inventory and delivery date")
        elif self.status == "UNAVAILABLE":
            if self.available_quantity is None or self.earliest_delivery_date is not None:
                raise ValueError("Unavailable SKU requires known inventory and null delivery date")
            if self.available_quantity >= self.requested_quantity:
                raise ValueError("Insufficient inventory must be less than requested quantity")
        else:
            if self.available_quantity is None or self.available_quantity < self.requested_quantity:
                raise ValueError("Fulfillable SKU must have sufficient inventory")
            if self.earliest_delivery_date is None:
                raise ValueError("Fulfillable SKU requires earliest delivery date")
            if self.status == "AVAILABLE" and self.earliest_delivery_date > self.requested_delivery_date:
                raise ValueError("AVAILABLE date must be on or before requested date")
            if self.status == "LATER_AVAILABLE" and self.earliest_delivery_date <= self.requested_delivery_date:
                raise ValueError("LATER_AVAILABLE date must be after requested date")
        return self


class ATPResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["SUCCESS", "INVALID_REQUEST"]
    results: list[ATPLine]
    reason_code: Literal["POSTAL_CODE_NOT_FOUND"] | None

    @model_validator(mode="after")
    def validate_envelope(self):
        if self.status == "SUCCESS" and self.reason_code is not None:
            raise ValueError("Successful response cannot have request-level reason_code")
        if self.status == "INVALID_REQUEST":
            if self.reason_code != "POSTAL_CODE_NOT_FOUND" or self.results:
                raise ValueError("Invalid ZIP3 must return empty results and POSTAL_CODE_NOT_FOUND")
        return self


class ATPToolError(RuntimeError):
    """Technical failure (not a business-level ATP status)."""


def validate_request(items: list[dict], postal_code: str, requested_delivery_date: str):
    if not items:
        raise ValueError("At least one item is required")
    parsed_items = [Item.model_validate(item) for item in items]
    if len({item.sku for item in parsed_items}) != len(parsed_items):
        raise ValueError("Duplicate SKUs are not supported; combine quantities")
    if not re.fullmatch(r"[0-9]{5}", postal_code):
        raise ValueError("postal_code must be a five-digit string")
    try:
        requested_date = date.fromisoformat(requested_delivery_date)
    except ValueError as exc:
        raise ValueError("requested_delivery_date must be YYYY-MM-DD") from exc
    if requested_date.isoformat() != requested_delivery_date:
        raise ValueError("requested_delivery_date must be YYYY-MM-DD")
    return parsed_items, requested_date


def validate_response(raw: object, items: list[Item], requested_date: date) -> dict:
    try:
        response = ATPResponse.model_validate(raw)
    except ValidationError as exc:
        raise ATPToolError("INVALID_ATP_RESPONSE: database returned an invalid contract") from exc
    if response.status == "SUCCESS":
        expected = {item.sku: item.quantity for item in items}
        actual = [line.sku for line in response.results]
        if len(actual) != len(expected) or set(actual) != set(expected):
            raise ATPToolError("INVALID_ATP_RESPONSE: SKU results do not match request")
        for line in response.results:
            if line.requested_quantity != expected[line.sku] or line.requested_delivery_date != requested_date:
                raise ATPToolError("INVALID_ATP_RESPONSE: quantity/date does not match request")
    return response.model_dump(mode="json")


def query_atp(items: list[dict], postal_code: str, requested_delivery_date: str) -> dict:
    """Execute the existing PostgreSQL function and validate the returned JSONB."""
    parsed_items, requested_date = validate_request(items, postal_code, requested_delivery_date)
    try:
        import psycopg
        from psycopg.types.json import Jsonb
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise ATPToolError("MCP server dependencies are not installed") from exc

    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise ATPToolError("DATABASE_URL is not configured")
    function_name = os.environ.get("ATP_DB_FUNCTION", "check_fulfillment_feasibility")
    # Never interpolate an arbitrary SQL identifier supplied by a tool caller.
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)?", function_name):
        raise ATPToolError("Invalid configured ATP function name")
    from psycopg import sql
    identifier = sql.SQL(".").join(sql.Identifier(part) for part in function_name.split("."))
    timeout = int(os.environ.get("ATP_DB_TIMEOUT_SECONDS", "10"))
    max_size = int(os.environ.get("ATP_POOL_MAX_SIZE", "5"))
    try:
        # Pool is intentionally local for a minimal standalone demo; production can
        # move it to a server-lifetime shared resource.
        with ConnectionPool(conninfo=db_url, min_size=0, max_size=max_size, timeout=timeout) as pool:
            with pool.connection(timeout=timeout) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT set_config('statement_timeout', %s, true)",
                        (str(int(timeout * 1000)),)
                    )
                    cur.execute(
                        sql.SQL("SELECT {}(%s::jsonb, %s::text, %s::date)").format(identifier),
                        (Jsonb([item.model_dump() for item in parsed_items]), postal_code, requested_date),
                    )
                    row = cur.fetchone()
        if row is None or row[0] is None:
            raise ATPToolError("INVALID_ATP_RESPONSE: database returned no response")
        return validate_response(row[0], parsed_items, requested_date)
    except ATPToolError:
        raise
    except (psycopg.Error, OSError, TimeoutError) as exc:
        import traceback
        import sys

        traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)

        raise ATPToolError(
            "ATP_DATABASE_ERROR: fulfillment verification temporarily unavailable"
        ) from exc