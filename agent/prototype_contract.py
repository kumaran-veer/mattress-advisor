"""Translate graph state into a recommendation request and a safe local reply."""
from decimal import Decimal, InvalidOperation


def product_fit_notices(assessments, requirements):
    notices = []
    for item in assessments:
        requirement = requirements.get(item.get("requirement_id"), {})
        label = requirement.get("desired_outcome") or item.get("preference") or requirement.get("description")
        if not label:
            continue
        if item.get("knowledge_status") in {"UNKNOWN", "CONFLICTING", "NOT_INVESTIGATED"}:
            kind = "unverified"
        elif item.get("alignment") == "CONTRARY":
            kind = "mismatch"
        elif item.get("alignment") == "WEAK":
            kind = "partial"
        else:
            continue
        notice = {"kind": kind, "label": label, "detail": item.get("reason")}
        if notice not in notices:
            notices.append(notice)
    return notices


def recommendation_request(requirements, language):
    preferences = requirements.get("preferences", [])
    if any(p.get("needs_clarification") or not p.get("description") for p in preferences):
        return None

    items = []
    for preference in preferences:
        mandatory = (preference.get("constraint_type") == "hard"
                     or preference.get("source_type") == "explicit_constraint")
        exclusion = preference.get("operator") in {"neq", "not_contains", "not_in"}
        importance = preference.get("importance", "unspecified")
        items.append({"description": preference["description"],
                      "requirement_type": ("EXCLUSION" if exclusion else "MANDATORY") if mandatory else "PREFERENCE",
                      "priority": importance.upper() if importance in {"high", "medium", "low"} else "UNSPECIFIED"})

    position = requirements.get("sleep_position")
    if position in {"side", "back", "stomach"} and not any(
        p.get("attribute") == "sleep_position" for p in preferences
    ):
        items.append({"description": f"Suitable for {position} sleeping",
                      "requirement_type": "PREFERENCE", "priority": "UNSPECIFIED"})

    return {
        "size": requirements["size"],
        "postal_code": requirements["postal_code"],
        "budget": requirements["budget"],
        "delivery_date": requirements["requested_delivery_date"],
        "budget_flexible": False,
        "delivery_flexible": False,
        "language": language,
        **({"brand_choice": requirements["brand_choice"]} if requirements.get("brand_choice") else {}),
        "requirements": items,
    }


def validated_options(result):
    stages = result.get("stage_status", {})
    matches = result.get("top_matches", [])
    if (result.get("status") != "COMPLETE" or result.get("ranking_mode") != "LLM"
            or any(stages.get(stage) != "PASS" for stage in ("ASSESSMENT", "COMPARISON", "RANKING"))):
        return []
    mandatory = {item["id"] for item in result.get("requirements", [])
                 if item.get("requirement_type") in {"MANDATORY", "EXCLUSION"}}
    options = []
    for match in matches:
        candidate = match["candidate"]
        confirmed = {item.get("requirement_id") for item in match.get("preference_assessments", [])
                     if item.get("mandatory_satisfied") == "YES" and item.get("evidence_refs")}
        try:
            price = Decimal(str(candidate["price"]))
        except (InvalidOperation, KeyError):
            return []
        if not mandatory <= confirmed or not price.is_finite() or price < 0:
            return []
        options.append((candidate.get("name") or candidate["sku"], price))
    return options


def verified_display_matches(result, preferred_brand=None):
    """Use the verified order, with brand as a display tie-breaker only."""
    if not validated_options(result):
        return []
    matches = list(result["top_matches"])
    shown = {row["candidate"]["sku"] for row in matches}
    ranks = result.get("ranking_metadata", {})
    extra = [
        row for row in result.get("evaluations", [])
        if row.get("category") == "TOP_MATCH" and row["candidate"]["sku"] in ranks
        and row["candidate"]["sku"] not in shown
        and validated_options({**result, "top_matches": [row]})
    ]
    matches.extend(sorted(extra, key=lambda row: ranks[row["candidate"]["sku"]]["rank"]))
    comparisons = {
        frozenset((pair["sku"], pair["comparison_sku"])): pair
        for pair in result.get("validated_intermediate_results", {}).get("comparisons", [])
    }

    def equivalent(first, second):
        left, right = first["candidate"], second["candidate"]
        pair = comparisons.get(frozenset((left["sku"], right["sku"])))
        if (not pair or left.get("currency") != right.get("currency")
                or Decimal(str(left["price"])) != Decimal(str(right["price"]))
                or first.get("fulfillment", {}).get("earliest_delivery_date")
                != second.get("fulfillment", {}).get("earliest_delivery_date")):
            return False
        def fit(row):
            return {item["requirement_id"]: (item.get("knowledge_status"), item.get("alignment"))
                    for item in row.get("preference_assessments", [])}
        return fit(first) == fit(second) and all(
            detail.get("relative_alignment") in {"COMPARABLE", "UNCERTAIN"}
            for detail in pair.get("preference_comparisons", [])
        )

    brands = set()
    for index in range(min(3, len(matches))):
        brand = matches[index]["candidate"].get("brand_id")
        prefer = preferred_brand and matches[index]["candidate"].get("brand_name") != preferred_brand
        if prefer or brand and brand in brands:
            for j in range(index + 1, len(matches)):
                if not all(equivalent(matches[j], other) for other in matches[index:j]):
                    break
                alternate_brand = matches[j]["candidate"].get("brand_id")
                preferred = matches[j]["candidate"].get("brand_name") == preferred_brand
                if (prefer and preferred) or (not prefer and alternate_brand and alternate_brand not in brands):
                    matches.insert(index, matches.pop(j))
                    brand = alternate_brand
                    break
        if brand:
            brands.add(brand)
    return matches


def render_recommendation(result, language):
    french = language == "fr"
    if result.get("status") == "NO_BRAND_MATCH":
        brand = result["brand"].title()
        return (f"Je n’ai trouvé aucun matelas {brand} qui respecte vos critères. Voulez-vous que je cherche dans d’autres marques ?"
                if french else f"I couldn’t find a {brand} mattress that meets your requirements. Would you like me to check other brands?")
    if result.get("status") == "NEEDS_INPUT":
        topic = result.get("clarification_topic")
        if topic:
            return (f"Que recherchez-vous précisément concernant {topic} ?" if french
                    else f"What specifically would you like me to look for regarding {topic}?")
        return ("Pouvez-vous préciser les critères qui sont indispensables ?" if french
                else "Could you clarify which of your requirements are essential?")
    options = validated_options(result)
    if not options:
        if result.get("error_type") == "EvaluationLimitReached":
            return ("La limite du mode d’essai a interrompu la recherche avant la vérification des recommandations."
                    if french else "The preview reached its usage limit before I could verify recommendations.")
        if any(error.get("error_type") == "EvaluationLimitReached"
               for error in result.get("synthesis_errors", [])):
            return ("J’ai trouvé des options, mais la limite du mode d’essai a interrompu leur vérification."
                    if french else "I found options, but the preview reached its usage limit before I could verify them.")
        failed = next((stage for stage in ("ASSESSMENT", "COMPARISON", "RANKING")
                       if result.get("stage_status", {}).get(stage) == "FAILED"), None)
        if failed == "ASSESSMENT":
            return ("J’ai trouvé des options, mais je n’ai pas pu vérifier leur adéquation à vos critères. Je peux réessayer."
                    if french else "I found options, but couldn’t verify how well they match your preferences. I can try again.")
        if failed in {"COMPARISON", "RANKING"}:
            return ("J’ai trouvé des options, mais je n’ai pas pu confirmer laquelle recommander en premier. Je peux reprendre la comparaison."
                    if french else "I found options, but couldn’t verify which one to recommend first. I can try the comparison again.")
        if result.get("status") in {"UNAVAILABLE", "INTERPRETATION_FAILED"}:
            return ("Je n’ai pas pu terminer la recherche. Je peux réessayer."
                    if french else "I couldn’t complete the recommendation check. I can try again.")
        return ("Je n’ai pas pu confirmer une recommandation qui respecte vos critères."
                if french else "I couldn’t verify a recommendation that meets your requirements.")
    heading = "Options à considérer" if french else "Options to consider"
    return "\n".join([heading, *(f"• {name} — USD {price:,.2f}" for name, price in options)])
