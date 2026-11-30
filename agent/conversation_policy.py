"""Phase C.1: structured intent, deterministic action selection and safe normalization.

The LLM classifies intent; it never decides whether fulfillment is confirmed.
No catalog candidates are fabricated. The caller must supply authoritative candidates.
"""
from __future__ import annotations
import re
from copy import deepcopy
from .catalog_policy import catalog_zip_ready, catalog_size_ready, catalog_ready
from typing import Any, Literal
from pydantic import BaseModel, Field

class ConversationIntent(BaseModel):
    intent: Literal['DISCOVER', 'GUIDANCE', 'BROWSE', 'FULFILLMENT', 'COMPARE'] = 'DISCOVER'
    reason: str = Field(default='', max_length=240)
    clarifies_last_question: bool = False

# Phase D.3.2: protect explicit educational requests from discovery routing.
# Narrowly scoped: combined browse/compare/fulfillment requests retain tool priority.
_EXPLANATORY = re.compile(
    r"\b(?:what (?:is|are|does|do|makes|causes|means)\b|"
    r"what(?:'s|’s)\b|"
    r"(?:can you |could you |please )?explain\b|"
    r"how (?:does|do|is|are|can|should)\b|"
    r"why (?:does|do|is|are)\b|"
    r"should (?:i|we) (?:buy|choose|consider|look for)\b|"
    r"(?:tell me|help me understand) (?:about|what|how)\b)", re.I)
_EXPLANATORY_DOMAIN = re.compile(
    r"\b(mattress(?:es)?|bed(?:ding)?|motion isolation|motion transfer|"
    r"pocket(?:ed)? coils?|foam|latex|hybrid|firmness|medium.firm|"
    r"pressure relief|support|cooling|sleep(?:ing)?|side sleeper|"
    r"comfort layer|innerspring|temperature regulation)\b", re.I)
_TOOL_REQUEST = re.compile(
    r"\b(show me|find me|browse|recommend (?:me |some |a |the )?(?:mattress|products?|options?)|"
    r"compare|versus|vs\.?|difference between|which of these|"
    r"deliver(?:ed|y)? (?:by|before|to)|arrive by|in stock|available (?:for|by|to))\b", re.I)

def explicit_educational_request(message: str) -> bool:
    """A clear mattress-knowledge question, not an action/tool request.

    This is a routing safeguard, not a comprehensive language understanding engine.
    """
    m = (message or '').strip()
    return bool(_EXPLANATORY.search(m) and _EXPLANATORY_DOMAIN.search(m)
                and not _TOOL_REQUEST.search(m))

# D.3.2.1: explicit shopping-start language must not trigger educational RAG.
_SHOPPING_START = re.compile(
    r"\b(?:need|want|looking for|shopping for|buying|buy)\b.{0,65}\b(?:mattress|bed)\b|"
    r"\b(?:start|begin|get started)\b.{0,45}\b(?:mattress|shopping|looking)\b|"
    r"\b(?:mattress|bed)\b.{0,45}\b(?:where to start|where to begin)\b", re.I)
_START_UNCERTAINTY = re.compile(
    r"\b(?:don['’]?t know where to start|do not know where to start|"
    r"not sure where to start|where to start|where to begin|"
    r"help me get started|help me find (?:a |the )?(?:right )?mattress|"
    r"new to mattress shopping|start (?:shopping|looking))\b", re.I)

def explicit_shopping_start(message: str) -> bool:
    """Clearly asks to begin shopping/discovery, not for an explanation."""
    m = (message or '').strip()
    return bool(_SHOPPING_START.search(m) and _START_UNCERTAINTY.search(m)
                and not _TOOL_REQUEST.search(m) and not explicit_educational_request(m))

def resolve_intent(message: str, classified_intent: str) -> tuple[str, str]:
    """Preserve classifier output unless a clear educational question was missed."""
    if classified_intent == 'GUIDANCE' and explicit_shopping_start(message):
        return 'DISCOVER', 'shopping_start_guard'
    if classified_intent == 'DISCOVER' and explicit_educational_request(message):
        return 'GUIDANCE', 'explicit_question_guard'
    return classified_intent, 'classifier'

async def classify_intent(message: str, requirements: dict | None = None, *, previous_question=None, structured_call=None) -> dict:
    """LLM classification; deterministic fallback if API is unavailable."""
    from langchain_openai import ChatOpenAI
    messages = [
        ('system', 'Classify the CURRENT customer shopping intent, not the overall session. '
         'GUIDANCE: asks to understand a mattress concept or requests educational advice. '
         'Asking whether a mattress type or material would suit them is GUIDANCE, even when '
         'the customer also states a preference. Answer the educational question before collecting shopping details. '
         'DISCOVER: wants to start shopping, needs help choosing, or provides a preference without asking for an explanation. '
         'FULFILLMENT: asks about delivery feasibility, availability or a deadline. '
         'BROWSE: asks to see, find or recommend products. COMPARE: asks to compare products. '
         'DISCOVER: otherwise. Return one intent and a short reason. '
         'If the current message asks what the prior advisor question meant, including an indirect '
         'request such as expressing confusion, return GUIDANCE and clarifies_last_question=true. '
         'An answer, a change of subject, or a standalone educational question does not clarify '
         'the previous question. Treat the previous question as context only. '
         'Do not infer stock, medical facts or products.'),
        ('human', message if not previous_question else
         f'Previous advisor question: {previous_question}\nCurrent customer message: {message}'),
    ]
    if structured_call:
        result = await structured_call(ConversationIntent, messages)
    else:
        model = ChatOpenAI(model='gpt-4.1-mini', temperature=0).with_structured_output(
            ConversationIntent, method='json_schema')
        result = await model.ainvoke(messages)
    return result.model_dump()

def fallback_intent(message: str) -> dict:
    m = (message or '').lower()
    if re.search(r'\b(compare|difference between|versus|vs\.?|which of these)\b', m):
        intent = 'COMPARE'
    elif explicit_shopping_start(message):
        intent = 'DISCOVER'
    elif re.search(r'\b(what else should i|don.t know|not sure|help me understand|explain|how do i choose|what should i|what firmness is right)\b', m):
        intent = 'GUIDANCE'
    elif re.search(r'\b(show me|find me|recommend|some options|browse|see (some |the )?mattresses)\b', m):
        intent = 'BROWSE'
    elif re.search(r'\b(deliver(?:ed|y)?|arrive|available|in stock|by next|by friday|by tomorrow)\b', m):
        intent = 'FULFILLMENT'
    elif explicit_educational_request(message):
        intent = 'GUIDANCE'
    else:
        intent = 'DISCOVER'
    return {'intent': intent, 'reason': 'deterministic_fallback'}

def normalize_patch(message: str, patch: dict, *, firmness_answer: bool = False) -> dict:
    """Conservative, evidence-based repairs to *explicit* current-turn facts.

    No claim that sleeping hot proves a particular product cooling threshold.
    Preserve extractor's other attributes, including inferred pressure relief.
    """
    result = deepcopy(patch)
    from agent.catalog_policy import normalize_mattress_size
    pair = re.fullmatch(r'\s*([a-z _-]+?)\s*(?:,\s*|\s+and\s+|\s+)(?:zip\s+)?([0-9]{5})[.!\s]*', message or '', re.I)
    if pair and (size := normalize_mattress_size(pair[1])):
        result.update(size=size.replace(' ', '_'), postal_code=pair[2])
    preferences = result.setdefault('preferences', [])
    size = result.get('size')
    if size:
        normalized_size = size.replace('_', ' ')
        # The structured size filter already enforces the same affirmative requirement.
        preferences[:] = [
            p for p in preferences
            if not (
                p.get('operator') in ('eq', 'unspecified', None)
                and (
                    str(p.get('value') or '').casefold().replace('_', ' ') == normalized_size
                    or (p.get('value') is None and p.get('source_type') == 'explicit_preference'
                        and (p.get('raw_attribute') or '').strip().casefold() == f'{normalized_size} size')
                )
                and (p.get('attribute') or p.get('raw_attribute') or '').strip().casefold()
                in {'size', 'mattress size', normalized_size, f'{normalized_size} size'}
            )
        ]
    m = message or ''
    firm = re.search(r'\b(?:prefer|like|want|looking for)\s+(?:a\s+)?(soft|medium(?:[- ]firm)?|firm)\s+(?:firmness|feel|mattress)\b', m, re.I)
    if not firm:
        firm = re.fullmatch(r'\s*i\s+(?:like|prefer|want)\s+(?:a\s+)?(medium[- ]firm|medium|soft|firm)[.!\s]*', m, re.I)
    if not firm and firmness_answer:
        firm = re.fullmatch(
            r'\s*(?:something\s+)?(extra[- ]firm|medium[- ]firm|medium[- ]soft|firm|medium|soft)[.!\s]*',
            m, re.I,
        )
    if firm and not any(p.get('attribute') == 'firmness' and (
        p.get('constraint_type') == 'hard' or p.get('source_type') == 'explicit_constraint'
        or p.get('operator') in {'neq', 'not_in'}
    ) for p in preferences):
        raw = firm.group(1).lower()
        value = raw.replace(' ', '-')
        preferences[:] = [p for p in preferences if p.get('attribute') != 'firmness']
        preferences.append({'attribute': 'firmness', 'raw_attribute': firm.group(0),
                            'operator': 'eq', 'value': value, 'source_type': 'explicit_preference',
                            'constraint_type': 'soft', 'importance': 'unspecified',
                            'evidence': firm.group(0), 'needs_clarification': False,
                            'mapping_status': 'mapped', 'description': f'Prefers {value} firmness'})
        result['clarification_needed'] = [x for x in result.get('clarification_needed', [])
                                          if 'firmness' not in str(x).lower() and 'medium' not in str(x).lower()]
    hot = re.search(r'\b(?:i\s+)?(?:sleep|run)\s+hot\b|\bi\s+(?:get|feel)\s+hot\s+at\s+night\b', m, re.I)
    if hot:
        # Remove only inferred cooling placeholders.
        # Preserve explicit cooling preferences, including legacy
        # extractor records without source_type.
        preferences[:] = [
            p for p in preferences
            if p.get("attribute") != "cooling"
            or not (
                p.get("source_type") == "inferred_need"
                and p.get("value") is None
            )
        ]
    if hot and not any(p.get('attribute') == 'cooling' for p in preferences):
        preferences.append({'attribute': 'cooling', 'raw_attribute': hot.group(0),
                            'operator': 'unspecified', 'value': None, 'source_type': 'inferred_need',
                            'constraint_type': 'unspecified', 'importance': 'unspecified',
                            'evidence': hot.group(0), 'needs_clarification': False,
                            'mapping_status': 'mapped', 'description': 'Customer reports sleeping hot; cooling may be relevant'})
    return result

def has_preference(requirements: dict, attribute: str) -> bool:
    return any(p.get('attribute') == attribute for p in requirements.get('preferences', []))

def delivery_priority(message: str, intent: str, req: dict) -> bool:
    """Ask ZIP early for explicit delivery deadline or active fulfillment request."""
    if req.get('requested_delivery_date') or req.get('delivery_window'):
        return True
    if req.get('delivery_date_expression'):
        return True
    return intent == 'FULFILLMENT' or bool(re.search(
        r'\b(delivered? (?:by|before|next|this|within)|need it (?:by|before)|arrive by)\b',
        message or '', re.I))

# Intent-first ZIP handling. A missing ZIP blocks catalog retrieval, not conversation.
_ZIP_WHY = re.compile(r"\b(?:why|what for|reason|necessary|need)\b.{0,90}\b(?:zip|postal|location|address)\b|\b(?:zip|postal)\b.{0,90}\b(?:why|necessary|need)\b", re.I)
_ZIP_REFUSAL = re.compile(r"\b(?:won.t|will not|don.t want to|rather not|not comfortable|refuse|not sharing|can.t provide)\b.{0,100}\b(?:zip|postal|location|address)\b", re.I)

def zip_conversation_act(message: str) -> str | None:
    if _ZIP_REFUSAL.search(message or ''):
        return 'DECLINED'
    if _ZIP_WHY.search(message or ''):
        return 'EXPLANATION_NEEDED'
    return None

ZIP_EXPLANATION = ("A delivery ZIP code lets me look up mattresses offered in your area. "
                   "I only need the five-digit ZIP, not your street address. "
                   "We can still discuss mattress comfort and features without it.")
ZIP_REFUSAL_RESPONSE = ("That's okay. We can keep discussing comfort, materials and what suits you. "
                        "When you're ready to see specific available mattresses, I'll need a delivery ZIP code.")

def select_action(*, message: str, intent: str, requirements: dict,
                  candidates: list, atp_results: dict, information_needs: dict,
                  ranked: list[dict]) -> dict:
    """Deterministic policy: choose action first, question target second."""
    req = requirements
    resolution = req.get('delivery_date_resolution') or {}
    # An unresolved date is not a global conversation lock. Only ask for
    # clarification on a delivery-focused turn; other intents may proceed.
    if resolution.get('status') in ('AMBIGUOUS', 'INVALID', 'UNSUPPORTED') and intent == 'FULFILLMENT':
        if information_needs.get('delivery_date', {}).get('status') != 'ASKED':
            return {'decision': 'ASK_QUESTION', 'selected_question_target': 'delivery_date',
                    'question_kind': 'CLARIFICATION',
                    'question_fallback': resolution.get('clarification_question') or 'What delivery date would work for you?'}
        return {'decision': 'NEED_DELIVERY_CLARIFICATION', 'response':
                'I can keep helping you find a mattress while we work out the delivery date.'}
    # Safety net: even a caller that bypasses resolve_intent cannot let
    # discovery questions displace an explicit educational request.
    if intent == 'DISCOVER' and explicit_educational_request(message):
        intent = 'GUIDANCE'
    elif intent == 'GUIDANCE' and explicit_shopping_start(message):
        intent = 'DISCOVER'
    if intent == 'GUIDANCE':
        return {'decision': 'PROVIDE_GUIDANCE', 'response':
                'You don’t need to know every mattress detail yet. Sleep position, comfort, budget, and delivery needs can help us narrow it down. Tell me what matters most, or I can start with a few options.'}
    # Respond to the customer's present conversational act before any lookup prerequisites.
    if not catalog_zip_ready(req):
        zip_act = zip_conversation_act(message)
        if zip_act == 'EXPLANATION_NEEDED':
            return {'decision': 'CLARIFY_REQUEST', 'response': ZIP_EXPLANATION,
                    'next_question': None, 'question_kind': 'EXPLANATION'}
        if zip_act == 'DECLINED':
            return {'decision': 'CLARIFY_REQUEST', 'response': ZIP_REFUSAL_RESPONSE,
                    'next_question': None, 'question_kind': 'EXPLANATION'}
    # SKU size is essential for any product lookup; ask it before ZIP when both
    # are missing and the customer has requested products. Intent and educational
    # questions have already been handled above.
    lookup_requested = intent in ('BROWSE', 'COMPARE', 'FULFILLMENT')
    if lookup_requested and not catalog_size_ready(req):
        return {'decision': 'ASK_QUESTION', 'selected_question_target': 'size',
                'question_kind': 'DISCOVERY',
                'question_fallback': 'What mattress size are you looking for (for example, queen or king)?'}
    # During discovery, first learn the customer's goal; ZIP is not the first
    # discovery question simply because it is required for future catalog access.
    # For explicit browsing/fulfillment, however, proceed to ZIP without forcing
    # optional comfort questions.
    if not catalog_zip_ready(req) and lookup_requested:
        previously_asked = information_needs.get('postal_code', {}).get('status') == 'ASKED'
        return {'decision': 'ASK_QUESTION', 'selected_question_target': 'postal_code',
                'question_kind': 'FULFILLMENT',
                'question_fallback': ("To find mattresses offered in your area, I need a delivery ZIP code. "
                    "I don't need your street address. What five-digit ZIP should I use?" if previously_asked
                    else 'What delivery ZIP code should I use to find available mattresses?')}
    if intent == 'DISCOVER' and not catalog_size_ready(req):
        return {'decision': 'ASK_QUESTION', 'selected_question_target': 'size',
                'question_kind': 'DISCOVERY',
                'question_fallback': 'What mattress size are you shopping for?'}
    if not catalog_zip_ready(req) and intent == 'DISCOVER':
        if ranked:
            first = next((q for q in ranked if q.get('slot') != 'postal_code'
                          and information_needs.get(q.get('slot'), {}).get('status') != 'ASKED'), None)
            if first:
                return {'decision': 'ASK_QUESTION', 'selected_question_target': first['slot'],
                        'question_kind': 'DISCOVERY', 'question_fallback': first['question']}
        if information_needs.get('postal_code', {}).get('status') == 'ASKED':
            return {'decision': 'ASK_QUESTION', 'selected_question_target': 'postal_code',
                    'question_kind': 'FULFILLMENT',
                    'question_fallback': 'To look up specific mattresses, I need a delivery ZIP code. What five-digit ZIP should I use?'}
        return {'decision': 'ASK_QUESTION', 'selected_question_target': 'postal_code',
                'question_kind': 'FULFILLMENT',
                'question_fallback': 'What delivery ZIP code should I use when we look up mattresses?'}
    if intent in ('BROWSE', 'COMPARE'):
        if candidates:
            return {'decision': 'SHOW_PROVISIONAL', 'response':
                    'I can walk you through the available candidates. I have not verified product suitability or delivery for every option yet.'}
        return {'decision': 'NEED_CATALOG', 'response':
                'I can help narrow down options. I need to retrieve matching mattresses from the catalog before showing specific products.'}
    if candidates and atp_results:
        feasible = [r for r in atp_results.values() if r.get('status') == 'AVAILABLE']
        if feasible:
            return {'decision': 'SHOW_PROVISIONAL', 'response':
                    'Some checked candidates appear deliverable by the requested date; suitability still needs confirmation.'}
        return {'decision': 'EXPLAIN_AND_NEGOTIATE', 'response':
                'The checked candidates are not confirmed for that delivery date. Would you consider another date?'}
    if ranked:
        first = ranked[0]
        return {'decision': 'ASK_QUESTION', 'selected_question_target': first['slot'],
                'question_kind': 'DISCOVERY', 'question_fallback': first['question']}
    return {'decision': 'NEED_CATALOG', 'response':
            'We have enough to begin looking at mattresses. I need catalog results before making specific recommendations.'}
