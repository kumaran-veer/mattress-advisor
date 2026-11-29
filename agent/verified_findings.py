"""Product-scoped facts that the recommendation stages may consume without reclassification."""

import re

# These patterns recognize explicit source language, never customer intent.
_MEMORY_FOAM_LAYER = re.compile(
    r"\blayer of (?:advanced )?memory foam\b|\bairflx memory foam\b", re.IGNORECASE,
)
_NEGATIVE_OR_CONDITIONAL = re.compile(
    r"\b(?:no|not|never|without|free|optional|if|instead|alternative|unlike|may|could)\b",
    re.IGNORECASE,
)


def documented_memory_foam(records):
    """Find a named, affirmative component in a product-specific manufacturer passage."""
    for ref, record in records.items():
        if record.get("source_type") != "MANUFACTURER":
            continue
        text = record.get("content", {}).get("retrieval_text", "")
        for line in text.splitlines():
            match = _MEMORY_FOAM_LAYER.search(line)
            if match and not _NEGATIVE_OR_CONDITIONAL.search(line):
                return ref, match.group()
    return None


def excerpt_covers_focus(excerpt, focus):
    """Require the named outcome's scope in its literal evidence, allowing a regular plural."""
    term = focus.strip().casefold()
    return bool(term and re.search(r"(?<!\w)" + re.escape(term) + r"s?(?!\w)", excerpt.casefold()))


def catalog_temperature_distinction(records):
    """Return the reference for a catalog that classifies cooling and temperature separately."""
    for ref, record in records.items():
        if record.get("source_type") != "CATALOG":
            continue
        content = record.get("content", {})
        fields = content.get("additional_attributes", {})
        flag = content.get("canonical", {}).get("cooling") or {}
        regulating = fields.get("Temperature Regulating") or {}
        if flag.get("value") == "No" and regulating.get("value") == "Yes":
            return ref
    return None


_LISTED_SLEEP_POSITIONS = {
    "Side Sleeper": frozenset({"SIDE"}),
    "Back Sleeper": frozenset({"BACK"}),
    "Stomach Sleeper": frozenset({"STOMACH"}),
    "Back or Stomach Sleeper": frozenset({"BACK", "STOMACH"}),
}


def catalog_sleep_position(records, position):
    """Resolve a positive catalog listing without treating unlisted positions as exclusions."""
    listings = {}
    for ref, record in records.items():
        if record.get("source_type") != "CATALOG":
            continue
        field = record.get("content", {}).get("additional_attributes", {}).get("Sleep Position (Suits)") or {}
        value = field.get("value")
        if value in _LISTED_SLEEP_POSITIONS:
            listings.setdefault(value, ref)
    if len(listings) != 1:
        return None
    label, ref = next(iter(listings.items()))
    return ref, label, position in _LISTED_SLEEP_POSITIONS[label]


def documented_cooling_construction(records):
    """Find product-owned, model-wide construction documentation without taking marketing as a test."""
    for ref, record in records.items():
        if record.get("source_type") != "STRUCTURED":
            continue
        attribute = record.get("content", {}).get("attributes", {}).get("cooling_construction_features") or {}
        if attribute.get("status") == "KNOWN" and any(
            value.get("applicability") == "MODEL_WIDE" and value.get("value_code") and value.get("evidence")
            for value in attribute.get("values", [])
        ):
            return ref
    return None


def quoted_firmness_values(records, quote):
    """Resolve a literal quoted firmness label from product-owned catalog or model-wide evidence."""
    normalized = " ".join(quote.casefold().split())
    field, separator, label = normalized.partition(":")
    structured_quote = label.strip() if separator and field.strip() == "firmness" else normalized
    matches = set()
    for record in records:
        content = record.get("content", {})
        if record.get("source_type") == "CATALOG":
            entry = content.get("canonical", {}).get("firmness") or {}
            value = entry.get("value")
            if isinstance(value, str) and value.strip():
                label = " ".join(value.casefold().split())
                field = " ".join(str(entry.get("field", "")).casefold().split())
                if normalized in (label, f"{field}: {label}"):
                    matches.add(label.replace(" ", "_").replace("-", "_"))
        elif record.get("source_type") == "STRUCTURED":
            entry = content.get("attributes", {}).get("overall_firmness") or {}
            if entry.get("status") != "KNOWN":
                continue
            for value in entry.get("values", []):
                code = value.get("value_code")
                if not code or value.get("applicability") != "MODEL_WIDE":
                    continue
                if any(structured_quote == " ".join(evidence.get("quote", "").casefold().split())
                       for evidence in value.get("evidence", [])):
                    matches.add(code.casefold())
    return matches
