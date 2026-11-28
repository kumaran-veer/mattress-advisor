"""D.3.3: conservative request clarification and recovery; separate from shopping slots."""
from __future__ import annotations
import re

YES = re.compile(r"^\s*(?:yes(?:,? exactly)?|yeah|yep|correct|exactly|that's right|that is right|you got it|yes please)[.! ]*\s*$", re.I)
NO = re.compile(r"^\s*(?:no|nope|not really|that's not it)[.! ]*\s*$", re.I)
MOTION = re.compile(r"\b(?:stops?|prevents?|reduces?|blocks?|limits?)\b.{0,55}\b(?:movement|motion|moving|partner (?:moving|turning))\b|\b(?:movement|motion)\b.{0,55}\b(?:stops?|prevents?|reduces?|blocks?|limits?)\b", re.I)
VAGUE = re.compile(r"\b(?:that (?:special |specific )?(?:thing|feature|one)|the (?:special |specific )?(?:thing|feature)|that one we (?:discussed|talked about)|the thing we talked about)\b", re.I)


def clarification_plan(message: str, pending: dict | None = None) -> dict:
    """Returns route, question, and recovery message. Avoid treating normal shopping as ambiguous."""
    m = (message or '').strip()
    if pending:
        if YES.fullmatch(m) and pending.get('hypothesis') == 'motion isolation':
            return {'route': 'RECOVER_GUIDANCE', 'resolved_message': 'How does motion isolation help when shopping for a mattress for partners?', 'recovery': 'confirmed', 'original_goal': 'FIND_MATTRESS', 'pending': None}
        if NO.fullmatch(m):
            return {'route': 'CLARIFY_REQUEST', 'question': 'Got it. Could you describe what the feature does, or what you want it to help with?', 'pending': {'original': pending.get('original', ''), 'hypothesis': None, 'attempts': int(pending.get('attempts', 0)) + 1}}
        if not m:
            return {'route': 'CLARIFY_REQUEST', 'question': 'Could you tell me a little more about what you mean?', 'pending': pending}
        # New substantive information or a new request: let the normal classifier handle it.
        return {'route': 'CONTINUE', 'pending': None}
    if not m:
        return {'route': 'CLARIFY_REQUEST', 'question': 'What would you like help with as you shop for a mattress?', 'pending': {'original': m, 'hypothesis': None, 'attempts': 1}}
    if re.fullmatch(r'(?:something|anything) better(?:,? please)?[.!?]*', m, re.I):
        return {'route': 'CLARIFY_REQUEST', 'question': 'What would you like to improve about your current mattress?', 'pending': {'original': m, 'hypothesis': None, 'attempts': 1}}
    if VAGUE.search(m):
        if MOTION.search(m):
            return {'route': 'CLARIFY_REQUEST', 'question': 'Are you thinking of motion isolation—the feature that helps you feel less movement when someone else shifts in bed?', 'pending': {'original': m, 'hypothesis': 'motion isolation', 'attempts': 1}}
        return {'route': 'CLARIFY_REQUEST', 'question': 'Could you tell me what that feature does, or what you want it to help with?', 'pending': {'original': m, 'hypothesis': None, 'attempts': 1}}
    return {'route': 'CONTINUE', 'pending': None}


def customer_facing_question(question: str, target: str | None, message: str) -> str:
    m = (message or '').lower()
    if target == 'sleep_position' and re.search(r"\b(?:don't know where to start|not sure where to start|where to start|help me get started|help me find|looking for a mattress|shopping for a mattress)\b", m):
        return 'Do you usually sleep on your side, back, or stomach?'
    return question


def naturalize_guidance(response: str) -> str:
    """Remove canned intent-mirroring openers; never change grounded factual claims."""
    response = re.sub(r"^\s*(?:You're curious about what [^.?!]+[.!?]|You asked (?:about|what) [^.?!]+[.!?])\s*", '', response or '', flags=re.I)
    return response.strip()

def discovery_response(question: str, target: str | None, message: str) -> str:
    """Brief, sales-associate-style lead-in, not a generic chatbot greeting every turn."""
    if not question:
        return ''
    question = customer_facing_question(question, target, message)
    m = (message or '').lower()
    if re.search(r"\b(?:don't know where to start|not sure where to start|where to start|help me get started|help me find|looking for a mattress|shopping for a mattress)\b", m):
        if target == 'sleep_position':
            return "I'd be happy to help you find the right mattress. Let's start with how you sleep, since that can make a big difference in comfort. " + question
        return "I'd be happy to help you narrow things down. " + question
    if target == 'sleep_position':
        return "Let's start with how you sleep. " + question
    return question
