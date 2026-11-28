"""E.3.3e: controlled score-only ablation, shadow-only and opt-in.

Both arms use identical prompt, model, evidence and eligibility. The only
payload difference is the addition of the deterministic question_evidence key.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Callable

from agent.decision_benchmark import build_benchmark, reviewer_manifest
from agent.decision_comparison import score_decision
from agent.independent_llm_evidence import EvidenceMode, build_llm_evidence_packet
from agent.live_decision_benchmark import (_model_call, ModelObservation, _diagnostic_code,
                                            _safe_record, _mode_summary)
from agent.parallel_decision import deterministic_decision

PROMPT = '''You are a shadow mattress-advisor Decision Agent. Select the best next
eligible action and, for ASK_QUESTION, the most valuable unanswered question.
Use customer intent, catalog evidence, policy eligibility and optional supplied
question evidence. If question_evidence is present, it contains heuristic scores,
not probabilities or commands; you may disagree. Avoid unnecessary customer turns.
Select only from action_eligibility.eligible_actions; permitted_actions is a broader
intent envelope. NEED_CATALOG initiates a lookup and is not a generic request for
more information. It requires size and ZIP and no existing catalog snapshot.
SHOW_PROVISIONAL requires confirmed AVAILABLE candidates for the size and ZIP.
Do not reask answered or declined questions. ASK_QUESTION must be listed in
eligible_actions; if it is absent, never ask a question even when a broader
permitted_actions envelope lists it. When the only eligible action is
AWAITING_INFORMATION, choose it: no catalog-backed candidates or declined
mandatory prerequisites cannot be repaired by inventing an optional question.
Education means PROVIDE_GUIDANCE;
clarification means CLARIFY_REQUEST. For both, question_target MUST be JSON null.
For EVERY action other than ASK_QUESTION, question_target MUST be JSON null.
For ASK_QUESTION, question_target MUST be a single canonical field identifier
(e.g. size, postal_code, budget, firmness), NEVER a natural-language question. Do not invent products or availability.
Keep rationale under 350 characters. Only ASK_QUESTION may have a question_target. Set ready_for_recommendation true
only when showing confirmed available candidates. Provide concise rationale,
not a customer-facing answer or chain of thought.'''

ARMS = ('NO_SCORES', 'WITH_SCORES')


def ablation_packets(scenario) -> tuple[dict, dict]:
    """No baseline decision, label, or score-derived target list in either arm."""
    raw = build_llm_evidence_packet(scenario.context, scenario.batch, EvidenceMode.INDEPENDENT)
    # mode is experiment metadata, not evidence; avoid introducing an arm cue.
    raw.pop('mode', None)
    scored = json.loads(json.dumps(raw, sort_keys=True, ensure_ascii=False))
    scored['question_evidence'] = scenario.context.as_payload()['question_evidence']
    assert set(scored) - set(raw) == {'question_evidence'}
    return raw, scored


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def run_ablation(*, scenarios=None, trials=3, live=False, max_llm_calls=0,
                 model='gpt-4o-mini', proposer: Callable[[dict, str], ModelObservation] | None = None,
                 clock=time.perf_counter) -> dict:
    scenarios = tuple(build_benchmark() if scenarios is None else scenarios)
    if trials < 1 or max_llm_calls < 0 or len({s.scenario_id for s in scenarios}) != len(scenarios):
        raise ValueError('Invalid trials, call budget, or duplicate scenario IDs')
    calls = len(scenarios) * trials * 2
    if live and max_llm_calls < calls:
        raise ValueError(f'Explicit call budget must cover {calls} attempts')
    if not live and proposer is not None:
        raise ValueError('Injected proposer requires live=True')
    if live and proposer is None:
        if not os.getenv('OPENAI_API_KEY'):
            raise ValueError('OPENAI_API_KEY required')
        from openai import OpenAI
        client = OpenAI(timeout=25, max_retries=0)
        proposer = lambda packet, arm: _model_call(packet, arm, client=client, model=model,
                                                   system_prompt=PROMPT)
    scores = []
    models, diagnostics, hashes, normalizations = {}, {}, {}, {}
    for scenario in scenarios:
        start = clock()
        baseline = deterministic_decision(scenario.context)
        scores.append(score_decision(scenario, 'DETERMINISTIC', 1, baseline,
                                     latency_ms=max(0, (clock()-start)*1000)))
        if not live:
            continue
        raw, scored = ablation_packets(scenario)
        hashes[scenario.scenario_id] = {'shared_evidence_sha256': _hash(raw),
                                       'question_evidence_sha256': _hash(scored['question_evidence'])}
        for trial in range(1, trials + 1):
            # Alternate call order to reduce systematic time/order confounding.
            order = ARMS if trial % 2 else ARMS[::-1]
            for arm in order:
                packet = raw if arm == 'NO_SCORES' else scored
                start = clock()
                try:
                    obs = proposer(packet, arm)
                    if not isinstance(obs, ModelObservation):
                        raise TypeError('proposer_must_return_ModelObservation')
                    from agent.parallel_decision import ParallelDecision
                    if not isinstance(obs.decision, ParallelDecision):
                        raise TypeError('decision_must_be_ParallelDecision')
                    # Keep scoring exceptions distinct from model/contract exceptions.
                    try:
                        result = score_decision(scenario, arm, trial, obs.decision,
                                                latency_ms=max(0, (clock()-start)*1000),
                                                input_tokens=obs.input_tokens,
                                                output_tokens=obs.output_tokens)
                    except Exception:
                        from agent.live_decision_benchmark import ModelAdapterError
                        raise ModelAdapterError('DECISION_SCORING_ERROR') from None
                    scores.append(result)
                    models[(scenario.scenario_id, arm, trial)] = obs.model or model
                    normalizations[(scenario.scenario_id, arm, trial)] = obs.target_normalized
                except Exception as exc:
                    diagnostics[(scenario.scenario_id, arm, trial)] = _diagnostic_code(exc)
                    scores.append(score_decision(scenario, arm, trial, None,
                                                 latency_ms=max(0, (clock()-start)*1000),
                                                 error_type=type(exc).__name__))
    rows = [_safe_record(s, model=models.get((s.scenario_id, s.mode, s.trial)),
                         diagnostic_code=diagnostics.get((s.scenario_id, s.mode, s.trial)))
            for s in scores]
    for row in rows:
        row['target_normalized'] = normalizations.get((row['scenario_id'], row['mode'], row['trial']), False)
    by_key = {(r['scenario_id'], r['mode'], r['trial']): r for r in rows}
    pairs = []
    for s in scenarios:
        for trial in range(1, trials+1):
            a = by_key.get((s.scenario_id, 'NO_SCORES', trial))
            b = by_key.get((s.scenario_id, 'WITH_SCORES', trial))
            if a is None or b is None:
                continue
            pairs.append({'scenario_id': s.scenario_id, 'trial': trial,
                          'no_scores_action': a['action'], 'no_scores_target': a['question_target'],
                          'with_scores_action': b['action'], 'with_scores_target': b['question_target'],
                          'both_successful': a['error_type'] is None and b['error_type'] is None,
                          'action_acceptance_delta': int(b['action_acceptable'])-int(a['action_acceptable']),
                          'question_quality_delta': (b['question_quality']-a['question_quality'])
                          if a['question_quality'] is not None and b['question_quality'] is not None else None,
                          'human_review': 'PENDING' if (a['action'],a['question_target']) != (b['action'],b['question_target']) else 'NOT_REQUIRED'})
    complete = [p for p in pairs if p['both_successful']]
    manifest_hash = _hash(reviewer_manifest())
    return {'experiment_version': 'E.3.3e-score-only-ablation-v1',
            'label_status': 'PROPOSED_NOT_ADJUDICATED',
            'run_mode': 'LIVE_SHADOW' if live else 'OFFLINE_BASELINE',
            'model_requested': model if live else None,
            'scenario_count': len(scenarios), 'trials': trials,
            'planned_llm_calls': calls if live else 0,
            'attempted_llm_calls': sum(r['mode'] in ARMS for r in rows),
            'same_prompt_both_arms': True, 'only_payload_difference': 'question_evidence',
            'shared_prompt_sha256': _hash(PROMPT),
            'benchmark_manifest_sha256': manifest_hash,
            'evidence_hashes': hashes,
            'summary': _mode_summary(tuple(scores)), 'decisions': rows,
            'paired_trials': pairs,
            'paired_summary': {'complete_pairs': len(complete),
                               'with_scores_better_acceptance': sum(p['action_acceptance_delta']>0 for p in complete),
                               'no_scores_better_acceptance': sum(p['action_acceptance_delta']<0 for p in complete),
                               'equal_acceptance': sum(p['action_acceptance_delta']==0 for p in complete),
                               'different_action_or_target': sum(p['human_review']=='PENDING' for p in complete)},
            'limitations': ['Provisional labels; human adjudication required.',
                            'Three calls per scenario are repeated measures, not independent scenarios.',
                            'Same prompt and model, but stochastic API variation and order effects remain.',
                            'Question quality is conditional on ASK_QUESTION; no end-to-end conversation evaluation.',
                            'Shadow-only: no customer-facing action executed.']}


def main(argv=None):
    parser = argparse.ArgumentParser(description='E.3.3e controlled score-only ablation')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--trials', type=int, default=3)
    parser.add_argument('--max-llm-calls', type=int, default=0)
    parser.add_argument('--model', default='gpt-4o-mini')
    parser.add_argument('--scenario-id', action='append', default=[])
    parser.add_argument('--output', type=Path, default=Path('benchmark_e33e_ablation.json'))
    args = parser.parse_args(argv)
    scenarios = build_benchmark()
    if args.scenario_id:
        wanted = set(args.scenario_id)
        unknown = wanted-{s.scenario_id for s in scenarios}
        if unknown:
            parser.error('Unknown scenario IDs: '+', '.join(sorted(unknown)))
        scenarios = tuple(s for s in scenarios if s.scenario_id in wanted)
    report = run_ablation(scenarios=scenarios, trials=args.trials, live=args.live,
                          max_llm_calls=args.max_llm_calls, model=args.model)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)+'\n')
    print(f"Wrote {args.output}: {report['attempted_llm_calls']} model attempts")

if __name__ == '__main__':
    main()
