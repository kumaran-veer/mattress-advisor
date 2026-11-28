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
