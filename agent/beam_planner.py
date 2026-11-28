"""Deterministic bounded beam search for next-best-question planning.

Answer branches are *hypotheses*, not predictions of customer responses.
Scores are heuristic until calibrated using catalog filtering statistics.
"""
from __future__ import annotations
from dataclasses import dataclass
from .question_lifecycle import is_answered

QUESTIONS = {
    "sleep_position": ("What position do you usually sleep in?", ("side", "back", "stomach", "mixed"), 3.0),
    "firmness": ("Do you prefer a softer, medium, or firmer feel?", ("soft", "medium", "firm"), 2.8),
    "partner": ("Will you share the mattress with a partner?", ("yes", "no"), 2.0),
    "cooling": ("Do you tend to sleep hot?", ("yes", "no"), 1.6),
    "materials": ("Do you have any material preferences or sensitivities?", ("latex", "foam", "hybrid", "none"), 1.0),
}

@dataclass(frozen=True)
class Path:
    keys: tuple[str, ...]
    score: float


def rank_questions(requirements: dict, *, width: int = 3, depth: int = 2,
                   information_needs: dict | None = None) -> list[dict]:
    """Return ranked first questions from a bounded, multi-step lookahead.

    Each hypothetical answer gets the same prior weight in V1; the score rewards
    information value, penalizes repeated questions, and discounts future steps.
    This is a planning baseline, not learned information gain.
    """
    if width < 1 or depth < 1:
        raise ValueError("width and depth must be positive")
    needs = information_needs or {}
    # A reported symptom (e.g. sleeping hot) is already useful context; do not
    # immediately ask the customer to restate it as a cooling preference.
    inferred = {p.get("attribute") for p in requirements.get("preferences", [])
                if p.get("source_type") == "inferred_need" and not p.get("needs_clarification")}
    missing = [k for k in QUESTIONS if k not in inferred and not is_answered(requirements, k)
               and needs.get(k, {}).get("status", "NOT_ASKED") not in
               ("ASKED", "DECLINED", "NOT_APPLICABLE", "ANSWERED")]
    beam = [Path((), 0.0)]
    for level in range(min(depth, len(missing))):
        expanded = []
        for path in beam:
            for key in missing:
                if key in path.keys:
                    continue
                _, answers, base_value = QUESTIONS[key]
                # Hypothetical answer branches have equal utility in this V1.
                # Branching explicitly would duplicate equivalent states; merge them.
                expected_value = base_value * (0.65 ** level)
                expanded.append(Path(path.keys + (key,), path.score + expected_value))
        beam = sorted(expanded, key=lambda p: (-p.score, p.keys))[:width]
    best_by_first: dict[str, float] = {}
    for path in beam:
        if path.keys:
            best_by_first[path.keys[0]] = max(best_by_first.get(path.keys[0], 0), path.score)
    return [
        {"slot": key, "question": QUESTIONS[key][0], "score": score}
        for key, score in sorted(best_by_first.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
