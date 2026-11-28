"""Safe provisional product display and optional progressive discovery."""
from __future__ import annotations
import re
from agent.beam_planner import rank_questions
from agent.question_lifecycle import record_question


def build_provisional(state: dict) -> dict:
    """Only display products that passed the eligibility evaluator; no suitability claims."""
    if state.get('decision') != 'SHOW_PROVISIONAL':
        return {}
    evidence = state.get('recommendation_evidence') or {}
    eligible = [p for p in evidence.get('candidates', []) if p.get('eligible') and p.get('sku') in evidence.get('eligible_skus', [])]
    if not eligible:
        return {'response': 'I can help find options, but I cannot yet confirm products against your delivery and budget requirements.',
                'next_question': None, 'trace': state.get('trace', []) + [{'event':'provisional_prepared','count':0,'question_target':None}]}
    # Product names are optional. Use the verified SKU, never invent a title.
    lines = []
    for p in eligible[:3]:
        label = str(p.get('name') or '').strip() or f"Mattress SKU {p['sku']}"
        price = p.get('price')
        suffix = f" — ${price}" if price is not None else ''
        lines.append(f"- {label} (SKU {p['sku']}){suffix}")
    summary = 'Here are options matching the requirements checked so far:\n' + '\n'.join(lines)
    summary += '\nThese are provisional options, not personalized comfort recommendations.'
    if (state.get('fulfillment_summary') or {}).get('promise_source') == 'SIMULATED_ATP':
        summary += ' Delivery feasibility comes from a simulator, not a confirmed delivery booking.'
    message = str(state.get('customer_message') or '')
    # Explicitly avoid pushing questions when the customer wants to browse without more discovery.
    opt_out = bool(re.search(r'\b(just show|show me (?:the )?options|no (?:more )?questions|don.t ask|skip (?:the )?questions)\b', message, re.I))
    needs = state.get('information_needs') or {}
    ranked = rank_questions(state.get('requirements') or {}, information_needs=needs)
    selected = next((q for q in ranked if needs.get(q['slot'], {}).get('status') not in ('ASKED','DECLINED','NOT_APPLICABLE','ANSWERED')), None)
    if opt_out or not selected:
        question, target = None, None
        new_needs, history = needs, state.get('question_history') or []
    else:
        question, target = selected['question'], selected['slot']
        new_needs, history = record_question(needs, state.get('question_history') or [], question=question,
                                            targets=[target], turn=state.get('conversation_turn', 0), kind='DISCOVERY')
        summary += '\n\n' + question
    return {'response': summary, 'next_question': question, 'selected_question_target': target,
            'information_needs': new_needs, 'question_history': history,
            'trace': state.get('trace', []) + [{'event':'provisional_prepared','count':len(eligible[:3]),'question_target':target}]}
