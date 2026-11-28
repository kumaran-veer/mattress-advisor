"""Translate graph state into a recommendation request and a safe local reply."""
from decimal import Decimal, InvalidOperation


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

    return {
        "size": requirements["size"],
        "postal_code": requirements["postal_code"],
        "budget": requirements["budget"],
        "delivery_date": requirements["requested_delivery_date"],
        "budget_flexible": False,
        "delivery_flexible": False,
        "language": language,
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


def render_recommendation(result, language):
    french = language == "fr"
    if result.get("status") == "NEEDS_INPUT":
        topic = result.get("clarification_topic")
        if topic:
            return (f"Que recherchez-vous précisément concernant {topic} ?" if french
                    else f"What specifically would you like me to look for regarding {topic}?")
        return ("Pouvez-vous préciser les critères qui sont indispensables ?" if french
                else "Could you clarify which of your requirements are essential?")
    options = validated_options(result)
    if not options:
        return ("Je n’ai pas pu confirmer une recommandation qui respecte vos critères."
                if french else "I couldn’t verify a recommendation that meets your requirements.")
    heading = ("Options à examiner dans le prototype" if french else "Options to review in the prototype")
    footer = ("La livraison est simulée. La qualité des recommandations est encore en cours d’évaluation."
              if french else "Delivery is simulated. Recommendation quality is still under evaluation.")
    return "\n".join([heading, *(f"• {name} — USD {price:,.2f}" for name, price in options), footer])
