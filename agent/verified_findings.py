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


def documented_firmness_values(records):
    """Read model-wide firmness labels from catalog and structured records."""
    labels = set()
    for record in records:
        content = record.get('content', {})
        if record.get('source_type') == 'CATALOG':
            entry = content.get('canonical', {}).get('firmness') or {}
            value = entry.get('value')
            if isinstance(value, str):
                code = value.upper().replace('-', '_').replace(' ', '_')
                if code in {'SOFT','MEDIUM_SOFT','MEDIUM','MEDIUM_FIRM','FIRM','EXTRA_FIRM'}:
                    labels.add(code)
        elif record.get('source_type') == 'STRUCTURED':
            entry = content.get('attributes', {}).get('overall_firmness') or {}
            if entry.get('status') == 'KNOWN':
                labels.update(value['value_code'] for value in entry.get('values', [])
                              if value.get('value_code') in {
                                  'SOFT','MEDIUM_SOFT','MEDIUM','MEDIUM_FIRM','FIRM','EXTRA_FIRM',
                              } and value.get('applicability') == 'MODEL_WIDE' and value.get('evidence'))
    return {label.lower().replace('_', '-') for label in labels}


def documented_firmness(records):
    """Read an unambiguous model-wide firmness label from cited records."""
    labels = documented_firmness_values(records)
    return next(iter(labels)) if len(labels) == 1 else None


_COOLING_DESIGN = re.compile(r'\bcooling cover\b|\b(?:pull|pulling|draw|drawing)\s+heat\s+away\b', re.I)


def manufacturer_cooling_design(records):
    """Find an explicit design description without treating it as a performance result."""
    return next((ref for ref, record in records.items()
                 if record.get('source_type') == 'MANUFACTURER' and _COOLING_DESIGN.search(
                     record.get('content', {}).get('retrieval_text', '')
                 )), None)


_DESIGN_DOCUMENTATION = {
    "edge_support_construction": re.compile(
        r"reinforced[- ]edge support coils|foam encased with superior firm foam for incredible edge to edge support",
        re.I,
    ),
    "motion_isolation_features": re.compile(
        r"motion separation foam|designed for responsiveness, support, and superior motion separation",
        re.I,
    ),
}


def documented_preference_source(records, code):
    """Return an affirmative model-wide fact or an explicit manufacturer design citation."""
    for ref, record in records.items():
        if record.get("source_type") != "STRUCTURED":
            continue
        entry = record.get("content", {}).get("attributes", {}).get(code) or {}
        if entry.get("status") != "KNOWN":
            continue
        for value in entry.get("values", []):
            if value.get("applicability") != "MODEL_WIDE" or not any(
                excerpt.get("quote") for excerpt in value.get("evidence", [])
            ):
                continue
            if code == "contains_natural_materials" and value.get("value_boolean") is True:
                return ref
            if code in _DESIGN_DOCUMENTATION and value.get("value_code"):
                return ref
    design = _DESIGN_DOCUMENTATION.get(code)
    if design:
        return next((ref for ref, record in records.items()
                     if record.get("source_type") == "MANUFACTURER" and design.search(
                         record.get("content", {}).get("retrieval_text", "")
                     )), None)
    return None


def documented_warranty_duration(records):
    """Read an unambiguous model-wide warranty duration from structured evidence."""
    durations = {}
    for ref, record in records.items():
        if record.get("source_type") != "STRUCTURED":
            continue
        field = record.get("content", {}).get("attributes", {}).get("warranty_duration") or {}
        if field.get("status") != "KNOWN":
            continue
        for value in field.get("values", []):
            months = value.get("value_number")
            if (value.get("applicability") == "MODEL_WIDE" and value.get("unit_code") == "month"
                    and type(months) in (int, float) and months > 0 and months % 1 == 0
                    and any(excerpt.get("quote") for excerpt in value.get("evidence", []))):
                durations.setdefault(int(months), ref)
    return next(iter(durations.items())) if len(durations) == 1 else None


def documented_adjustable_base(records):
    """Resolve an unambiguous model-wide compatibility field from owned records."""
    findings = {}
    for ref, record in records.items():
        content = record.get('content', {})
        if record.get('source_type') == 'CATALOG':
            field = content.get('additional_attributes', {}).get('Adjustable Base Compatible') or {}
            if field.get('value') in {'Yes', 'No'}:
                findings.setdefault(field['value'] == 'Yes', (ref, field['value']))
        elif record.get('source_type') == 'STRUCTURED':
            field = content.get('attributes', {}).get('adjustable_base_compatible') or {}
            if field.get('status') != 'KNOWN':
                continue
            for value in field.get('values', []):
                flag = value.get('value_boolean')
                if type(flag) is bool and value.get('applicability') == 'MODEL_WIDE':
                    for evidence in value.get('evidence', []):
                        if quote := evidence.get('quote', '').strip():
                            findings[flag] = (ref, quote)
                            break
    if len(findings) == 1:
        flag, (ref, quote) = next(iter(findings.items()))
        return flag, ref, quote
    return None
