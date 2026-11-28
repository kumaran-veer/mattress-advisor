"""D.3.1: context-aware selection among *eligible existing* question slots.

Preserves the Phase B lifecycle. Context scores are heuristic, not learned
information gain; never forces novelty when the highest-value slot is known.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass
import re
from agent.beam_planner import QUESTIONS, rank_questions
from agent.question_lifecycle import is_answered

@dataclass(frozen=True)
class ConversationPlan:
    goal: str
    concern: str
    question_target: str | None
    question_fallback: str | None
    max_questions: int = 1
    def to_dict(self): return asdict(self)

# Only existing Phase B slots are considered; no new lifecycle keys.
TOPICS = (
    ('motion isolation', r'\b(partner|motion|movement|moves|toss|turns)\b',
     {'materials': 5.0, 'firmness': 1.0, 'sleep_position': .5}),
    ('pressure relief', r'\b(side|shoulder|hip|pressure|pain)\b',
     {'firmness': 4.0, 'sleep_position': 2.0, 'materials': 1.0}),
    ('temperature regulation', r'\b(hot|cool|cooling|temperature|heat)\b',
     {'materials': 5.0, 'firmness': .5, 'sleep_position': .5}),
)
FALLBACKS = {
    ('motion isolation', 'materials'): 'Would you prefer the contouring feel of foam, or are you open to more responsive materials?',
    ('temperature regulation', 'materials'): 'Are you open to materials such as latex or hybrids if they help with breathability?',
    ('pressure relief', 'firmness'): 'Do you usually prefer a softer feel, medium-firm, or something firmer?',
}

def plan_guidance(message: str, requirements: dict, information_needs: dict | None = None) -> dict:
    m = message.lower()
    informational = bool(re.match(r'^\s*(what (is|does|are)|why\b|how (does|do)\b|explain\b|tell me about\b)', m))
    concern, bonuses = 'mattress selection', {'sleep_position': 2.0, 'firmness': 1.5}
    for label, pattern, weights in TOPICS:
        if re.search(pattern, m):
            concern, bonuses = label, weights
            break
    if informational:
        return ConversationPlan('ANSWER_DIRECTLY', concern, None, None).to_dict()

    needs = information_needs or {}
    inferred = {p.get('attribute') for p in requirements.get('preferences', [])
                if isinstance(p, dict) and p.get('source_type') == 'inferred_need'
                and not p.get('needs_clarification')}
    eligible = [k for k in QUESTIONS
                if k not in inferred and not is_answered(requirements, k)
                and needs.get(k, {}).get('status', 'NOT_ASKED') not in
                ('ASKED', 'DECLINED', 'NOT_APPLICABLE', 'ANSWERED')]
    if not eligible:
        return ConversationPlan('EXPLAIN_AND_DISCOVER', concern, None, None).to_dict()

    ranked = rank_questions(requirements, information_needs=needs)
    rank_scores = {x['slot']: float(x['score']) for x in ranked}
    # The bounded beam can omit an eligible slot; its Phase B base value still
    # participates so relevant material preferences aren't systematically hidden.
    def score(k):
        base = rank_scores.get(k, float(QUESTIONS[k][2]))
        return base + bonuses.get(k, 0.0)
    target = max(eligible, key=lambda k: (score(k), -list(QUESTIONS).index(k)))
    fallback = FALLBACKS.get((concern, target), QUESTIONS[target][0])
    return ConversationPlan('EXPLAIN_AND_DISCOVER', concern, target, fallback).to_dict()
