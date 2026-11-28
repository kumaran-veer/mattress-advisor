"""Pure, checkpoint-friendly information-need and question-history transitions."""
from __future__ import annotations
from copy import deepcopy
from typing import Any

PREFERENCE_SLOTS = {"firmness": "firmness", "cooling": "cooling", "materials": "material_composition"}
MATERIAL_ATTRIBUTES = {"material_composition", "comfort_layer_material", "coil_type"}


def is_answered(requirements: dict[str, Any], slot: str) -> bool:
    if slot == "delivery_date":
        return bool(requirements.get("requested_delivery_date") or requirements.get("delivery_window"))
    if slot not in PREFERENCE_SLOTS and slot not in {p.get("attribute") for p in requirements.get("preferences", [])}:
        return requirements.get(slot) is not None and requirements.get(slot) != ""
    attributes = MATERIAL_ATTRIBUTES if slot == "materials" else {PREFERENCE_SLOTS.get(slot, slot)}
    return any(p.get("attribute") in attributes and p.get("value") not in (None, "")
               and not p.get("needs_clarification", False)
               for p in requirements.get("preferences", []))


def reconcile_needs(previous_needs: dict | None, requirements: dict, slots: list[str]) -> dict:
    needs = deepcopy(previous_needs or {})
    for slot in slots:
        entry = needs.setdefault(slot, {"status": "NOT_ASKED", "asked_count": 0})
        if is_answered(requirements, slot):
            entry["status"] = "ANSWERED"
        elif entry["status"] == "ANSWERED":
            entry["status"] = "NOT_ASKED"  # explicit removal/correction of prior value
    return needs


def record_question(needs: dict, history: list, *, question: str,
                    targets: list[str], turn: int, kind: str = "DISCOVERY") -> tuple[dict, list]:
    needs, history = deepcopy(needs), deepcopy(history)
    # Avoid duplicate recording on repeated graph invocations of the same turn.
    if history and history[-1].get("turn") == turn and history[-1].get("question") == question:
        return needs, history
    record = {"question_id": f"q-{len(history)+1:06d}", "turn": turn,
              "question": question, "target_attributes": targets, "kind": kind, "status": "ASKED"}
    history.append(record)
    for slot in targets:
        entry = needs.setdefault(slot, {"status": "NOT_ASKED", "asked_count": 0})
        entry["status"] = "ASKED"
        entry["asked_count"] = entry.get("asked_count", 0) + 1
    return needs, history


def reconcile_history(history: list, requirements: dict) -> list:
    result = deepcopy(history or [])
    for item in result:
        if item.get("status") == "ASKED" and all(is_answered(requirements, slot) for slot in item.get("target_attributes", [])):
            item["status"] = "ANSWERED"
    return result
