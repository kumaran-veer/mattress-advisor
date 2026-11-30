"""E.3.1 normalized catalog contract. Pure data boundary; no graph/LLM calls."""
from __future__ import annotations
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Mapping, Sequence
from agent.catalog_policy import normalize_mattress_size, catalog_ready


class Availability(str, Enum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class EvidenceStatus(str, Enum):
    VERIFIED = "VERIFIED"
    INFERRED = "INFERRED"
    MISSING = "MISSING"


@dataclass(frozen=True)
class AttributeEvidence:
    status: EvidenceStatus
    source: str | None = None

    def __post_init__(self):
        if self.status == EvidenceStatus.VERIFIED and not self.source:
            raise ValueError("Verified attributes require a source")


@dataclass(frozen=True)
class CatalogCandidate:
    sku: str
    product_id: str
    name: str
    size: str
    price: Decimal | None
    currency: str
    availability: Availability
    firmness: str | None = None
    construction: str | None = None
    cooling: str | None = None
    materials: tuple[str, ...] = ()
    attributes: Mapping[str, AttributeEvidence] = field(default_factory=dict)
    delivery_promise_date: str | None = None
    source_system: str = "UNKNOWN"
    product_sku: str | None = None
    brand_id: int | None = None
    brand_name: str | None = None

    def __post_init__(self):
        if not self.sku.strip() or not self.product_id.strip() or not self.name.strip():
            raise ValueError("SKU, product_id and name are required")
        normalized = normalize_mattress_size(self.size)
        if normalized is None:
            raise ValueError(f"Unrecognized mattress size: {self.size!r}")
        object.__setattr__(self, "size", normalized)
        if self.price is not None and (not self.price.is_finite() or self.price < 0):
            raise ValueError("Price must be a finite nonnegative amount")
        if len(self.currency) != 3 or not self.currency.isalpha():
            raise ValueError("currency must be a three-letter code")
        object.__setattr__(self, "currency", self.currency.upper())
        for key in ("firmness", "construction", "cooling", "materials"):
            value = getattr(self, key)
            populated = bool(value)
            evidence = self.attributes.get(key)
            if populated and evidence is None:
                raise ValueError(f"{key} has value but no evidence status")
            if populated and evidence.status == EvidenceStatus.MISSING:
                raise ValueError(f"{key} populated but marked missing")
            if not populated and evidence and evidence.status != EvidenceStatus.MISSING:
                raise ValueError(f"{key} missing but marked {evidence.status}")
        if self.availability != Availability.AVAILABLE and self.delivery_promise_date:
            raise ValueError("Delivery promise requires AVAILABLE status")


@dataclass(frozen=True)
class CandidateBatch:
    candidates: tuple[CatalogCandidate, ...]
    requested_size: str
    requested_postal_code: str
    retrieved_at: str
    catalog_source: str
    warnings: tuple[str, ...] = ()

    def __post_init__(self):
        if not catalog_ready({"size": self.requested_size, "postal_code": self.requested_postal_code}):
            raise ValueError("Catalog lookup requires valid size and five-digit ZIP")
        normalized = normalize_mattress_size(self.requested_size)
        object.__setattr__(self, "requested_size", normalized)
        if not self.retrieved_at or not self.catalog_source:
            raise ValueError("retrieved_at and catalog_source are required")
        seen = set()
        for c in self.candidates:
            if c.size != normalized:
                raise ValueError(f"Candidate {c.sku} has mismatched size")
            if c.sku in seen:
                raise ValueError(f"Duplicate SKU: {c.sku}")
            seen.add(c.sku)

    def diagnostics(self) -> dict[str, Any]:
        fields = ("firmness", "construction", "cooling", "materials")
        return {
            "total": len(self.candidates),
            "available": sum(c.availability == Availability.AVAILABLE for c in self.candidates),
            "unavailable": sum(c.availability == Availability.UNAVAILABLE for c in self.candidates),
            "unknown_availability": sum(c.availability == Availability.UNKNOWN for c in self.candidates),
            "attribute_coverage": {
                key: {
                    "verified": sum(bool(getattr(c, key)) and c.attributes[key].status == EvidenceStatus.VERIFIED for c in self.candidates),
                    "inferred": sum(bool(getattr(c, key)) and c.attributes[key].status == EvidenceStatus.INFERRED for c in self.candidates),
                    "missing": sum(not bool(getattr(c, key)) for c in self.candidates),
                } for key in fields
            },
        }


def parse_price(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Boolean is not a price")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid price") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("Price must be finite and nonnegative")
    return amount


def make_candidate(data: Mapping[str, Any]) -> CatalogCandidate:
    """Explicit adapter input. Never infer missing product properties."""
    evidence = {}
    for k, v in (data.get("attributes") or {}).items():
        if k not in {"firmness", "construction", "cooling", "materials"}:
            raise ValueError(f"Unknown evidence field: {k}")
        evidence[k] = AttributeEvidence(EvidenceStatus(v["status"]), v.get("source"))
    return CatalogCandidate(
        sku=str(data["sku"]), product_id=str(data["product_id"]),
        name=str(data["name"]), size=str(data["size"]),
        price=parse_price(data.get("price")),
        currency=str(data.get("currency", "USD")),
        availability=Availability(data.get("availability", "UNKNOWN")),
        firmness=data.get("firmness"), construction=data.get("construction"),
        cooling=data.get("cooling"), materials=tuple(data.get("materials") or ()),
        attributes=evidence, delivery_promise_date=data.get("delivery_promise_date"),
        source_system=str(data.get("source_system", "UNKNOWN")),
        product_sku=data.get("product_sku"),
        brand_id=data.get("brand_id") or None,
        brand_name=data.get("brand_name"),
    )
