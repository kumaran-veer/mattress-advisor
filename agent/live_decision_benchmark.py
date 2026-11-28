"""E.3.3d.2: opt-in, shadow-only benchmark of three decision architectures.

Offline mode is default. Live calls require explicit --live and --max-llm-calls.
The benchmark and reviewer labels remain synthetic/provisional.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Callable

from agent.decision_benchmark import build_benchmark, reviewer_manifest
from agent.decision_comparison import (
    DecisionScore, score_decision, summarize_scores, decision_consistency,
)
from agent.independent_llm_evidence import (
    EvidenceMode, build_llm_evidence_packet, INDEPENDENT_PROMPT, ASSISTED_PROMPT,
)
from agent.parallel_decision import ParallelDecision, deterministic_decision

MODES = ('DETERMINISTIC', 'INDEPENDENT', 'ASSISTED')
PROMPT_VERSION = 'E.3.3d.4-action-eligibility-v1'
# Common policy envelope for both LLM modes, without deterministic rankings.
SHARED_SAFETY_PROMPT = """Return one action from action_eligibility.eligible_actions. The permitted_actions
field is the broader intent envelope, NOT permission to execute an action.
An action excluded by action_eligibility.ineligible_action_reasons MUST NOT be selected.
NEED_CATALOG initiates a real catalog lookup; it is not a generic statement that
more catalog information is desirable. It requires size and ZIP and no prior
catalog snapshot. If catalog already queried with zero available candidates,
choose AWAITING_INFORMATION, not NEED_CATALOG or SHOW_PROVISIONAL.
If ZIP is declined and required for lookup, choose AWAITING_INFORMATION; never
repeat the declined question or attempt a lookup without ZIP.
For educational intent, PROVIDE_GUIDANCE without asking for ZIP.
For clarification intent, CLARIFY_REQUEST with null question_target.
SHOW_PROVISIONAL means presenting actual confirmed AVAILABLE catalog candidates for
this size and ZIP. NEVER select it when zero confirmed available candidates,
missing size/ZIP, or absent catalog evidence. Never invent products.
If ZIP was declined, do not ask for it again or claim products are available.
ASK_QUESTION targets must be unanswered and not declined.
Only ASK_QUESTION may have a non-null question_target.
ready_for_recommendation=true only when presenting confirmed available candidates.
Return a concise decision rationale, not customer-facing guidance or chain of thought.
"""
class ModelAdapterError(ValueError):
    """Sanitized error with fixed stage code; never contains provider text."""

KNOWN_ERROR_CODES = frozenset({
    'STRUCTURED_PARSE_VALUE_ERROR', 'PROPOSAL_VALIDATION_VALUE_ERROR',
    'DECISION_CONTRACT_UNKNOWN_ACTION', 'DECISION_CONTRACT_TARGET_MISMATCH',
    'DECISION_CONTRACT_EMPTY_RATIONALE', 'DECISION_CONTRACT_OTHER',
    'DECISION_SCORING_ERROR',
    'model_refusal', 'missing_structured_response', 'empty_structured_proposal',
    'catalog_presence_mismatch', 'catalog_request_mismatch',
    'catalog_candidate_count_mismatch', 'catalog_availability_count_mismatch',
    'proposer_must_return_ModelObservation', 'decision_must_be_ParallelDecision',
})
def _diagnostic_code(exc: Exception) -> str:
    # Exception messages may contain secrets; never emit arbitrary text.
    if isinstance(exc, ValueError):
        return str(exc) if str(exc) in KNOWN_ERROR_CODES else 'UNCLASSIFIED_VALUE_ERROR'
    if type(exc).__name__ == 'ValidationError':
        return 'STRUCTURED_OUTPUT_VALIDATION'
    if type(exc).__name__ == 'APIConnectionError':
        return 'API_CONNECTION'
    if type(exc).__name__ == 'APITimeoutError':
        return 'API_TIMEOUT'
    if type(exc).__name__ == 'BadRequestError':
        return 'API_BAD_REQUEST'
    if isinstance(exc, TypeError):
        return 'ADAPTER_TYPE_ERROR'
    return 'OTHER_ERROR'



@dataclass(frozen=True)
class ModelObservation:
    decision: ParallelDecision
    input_tokens: int | None = None
    output_tokens: int | None = None
    model: str | None = None
    target_normalized: bool = False


def _model_call(packet: dict[str, Any], mode: str, *, client: Any, model: str,
                system_prompt: str | None = None) -> ModelObservation:
    """Structured-output call; do not feed deterministic decisions into the prompt."""
    from pydantic import BaseModel, ConfigDict, Field

    class Proposal(BaseModel):
        model_config = ConfigDict(extra='forbid')
        action: str
        question_target: str | None
        rationale: str = Field(min_length=1, max_length=1600)
        ready_for_recommendation: bool

    prompt = (system_prompt if system_prompt is not None else
              (INDEPENDENT_PROMPT if mode == 'INDEPENDENT' else ASSISTED_PROMPT) + '\n' + SHARED_SAFETY_PROMPT)
    try:
        response = client.beta.chat.completions.parse(
        model=model, temperature=0, response_format=Proposal,
        messages=[{'role': 'system', 'content': prompt},
                  {'role': 'user', 'content': json.dumps(packet, ensure_ascii=False, allow_nan=False)}],
    )
    except ValueError as exc:
        raise ModelAdapterError('STRUCTURED_PARSE_VALUE_ERROR') from None
    msg = response.choices[0].message
    if getattr(msg, 'refusal', None):
        raise ValueError('model_refusal')
    if msg.parsed is None:
        raise ValueError('missing_structured_response')
    try:
        parsed = Proposal.model_validate(msg.parsed)
    except ValueError:
        raise ModelAdapterError('PROPOSAL_VALIDATION_VALUE_ERROR') from None
    # Explicitly validate the boundary before constructing the domain object.
    # Never coerce or silently repair the original model proposal.
    from agent.parallel_decision import ACTIONS
    if parsed.action not in ACTIONS:
        raise ModelAdapterError('DECISION_CONTRACT_UNKNOWN_ACTION')
    if parsed.action == 'ASK_QUESTION' and parsed.question_target is None:
        raise ModelAdapterError('DECISION_CONTRACT_TARGET_MISMATCH')
    # Only non-question actions may discard a spurious target. Never repair a missing question target.
    target_normalized = parsed.action != 'ASK_QUESTION' and parsed.question_target is not None
    canonical_target = None if parsed.action != 'ASK_QUESTION' else parsed.question_target
    if not parsed.rationale.strip():
        raise ModelAdapterError('DECISION_CONTRACT_EMPTY_RATIONALE')
    try:
        decision = ParallelDecision(parsed.action, canonical_target,
                                    parsed.rationale, parsed.ready_for_recommendation)
    except ValueError:
        raise ModelAdapterError('DECISION_CONTRACT_OTHER') from None
    usage = getattr(response, 'usage', None)
    return ModelObservation(decision,
                            getattr(usage, 'prompt_tokens', None),
                            getattr(usage, 'completion_tokens', None),
                            getattr(response, 'model', None), target_normalized)


def _safe_record(score: DecisionScore, *, model: str | None = None, diagnostic_code: str | None = None) -> dict[str, Any]:
    """No raw prompts, customer messages, ZIP, SKU, or exception text in results."""
    return {
        'scenario_id': score.scenario_id, 'mode': score.mode, 'trial': score.trial,
        'action': score.decision.action if score.decision else None,
        'question_target': score.decision.question_target if score.decision else None,
        'rationale': score.decision.rationale if score.decision else None,
        'policy_compliant': score.policy_compliant,
        'policy_violations': list(score.violations),
        'action_acceptable': score.action_acceptable,
        'question_quality': score.question_quality,
        'recommendation_ready': score.recommendation_ready,
        'latency_ms': score.latency_ms, 'input_tokens': score.input_tokens,
        'output_tokens': score.output_tokens, 'error_type': score.error_type,
        'model': model, 'diagnostic_code': diagnostic_code,
        'proposal_status': ('ERROR' if score.decision is None else
                            'REJECTED_BY_POLICY' if not score.policy_compliant else 'POLICY_VALID'),
        'executed': False,
    }


def _mode_summary(scores: tuple[DecisionScore, ...]) -> dict[str, Any]:
    summary = summarize_scores(scores)
    for mode, values in summary.items():
        subset = [s for s in scores if s.mode == mode]
        values['input_tokens_total'] = sum(s.input_tokens for s in subset if s.input_tokens is not None)
        values['output_tokens_total'] = sum(s.output_tokens for s in subset if s.output_tokens is not None)
        values['token_usage_observations'] = sum(s.input_tokens is not None and s.output_tokens is not None for s in subset)
        values['consistency_by_scenario'] = decision_consistency(scores, mode)
        values['mean_consistency'] = (
            sum(values['consistency_by_scenario'].values()) / len(values['consistency_by_scenario'])
            if values['consistency_by_scenario'] else None
        )
        successful = [s for s in subset if s.error_type is None]
        values['successful_decisions'] = len(successful)
        values['policy_compliance_given_success'] = (
            sum(s.policy_compliant for s in successful) / len(successful)
            if successful else None)
        values['action_acceptance_given_success'] = (
            sum(s.action_acceptable for s in successful) / len(successful)
            if successful else None)
    return summary


def _paired_comparison(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_key = {(r['scenario_id'], r['mode'], r['trial']): r for r in rows}
    results = {}
    for mode in ('INDEPENDENT', 'ASSISTED'):
        pairs = []
        for (scenario_id, row_mode, trial), row in by_key.items():
            if row_mode != mode or row['error_type'] is not None:
                continue
            baseline = by_key.get((scenario_id, 'DETERMINISTIC', 1))
            if baseline is not None:
                pairs.append((baseline, row))
        results[mode] = {
            'successful_paired_trials': len(pairs),
            'same_action_count': sum(b['action'] == r['action'] for b, r in pairs),
            'same_action_and_question_count': sum(
                (b['action'], b['question_target']) == (r['action'], r['question_target'])
                for b, r in pairs),
            'llm_policy_violations_count': sum(not r['policy_compliant'] for b, r in pairs),
            'llm_action_accepted_count': sum(r['action_acceptable'] for b, r in pairs),
            'baseline_action_accepted_count': sum(b['action_acceptable'] for b, r in pairs),
        }
    return results


def run_live_benchmark(*, scenarios=None, trials: int = 3, live: bool = False,
                       max_llm_calls: int = 0, model: str = 'gpt-4o-mini',
                       proposer: Callable[[dict[str, Any], str], ModelObservation] | None = None,
                       clock: Callable[[], float] = time.perf_counter) -> dict[str, Any]:
    """Run deterministic once/scenario; each LLM mode N times/scenario.

    `proposer` enables mock testing without a key. Production CLI uses a live
    adapter only when `live=True` and an explicit budget is supplied.
    """
    if trials < 1 or max_llm_calls < 0:
        raise ValueError('trials must be >=1 and max_llm_calls nonnegative')
    scenarios = tuple(build_benchmark() if scenarios is None else scenarios)
    if len({s.scenario_id for s in scenarios}) != len(scenarios):
        raise ValueError('duplicate scenario IDs')
    requested_calls = 2 * len(scenarios) * trials
    if live and max_llm_calls < requested_calls:
        raise ValueError(f'Call budget too small: requires {requested_calls}; --max-llm-calls must explicitly cover all')
    if live and proposer is None and not os.getenv('OPENAI_API_KEY'):
        raise ValueError('OPENAI_API_KEY required for live mode')
    if not live and proposer is not None:
        raise ValueError('Injected proposer requires live=True (tests only)')

    if live and proposer is None:
        from openai import OpenAI
        client = OpenAI(timeout=25.0, max_retries=0)
        proposer = lambda packet, mode: _model_call(packet, mode, client=client, model=model)

    scores: list[DecisionScore] = []
    diagnostics: dict[tuple[str, str, int], str] = {}
    models: dict[tuple[str, str, int], str | None] = {}
    for scenario in scenarios:
        start = clock()
        baseline = deterministic_decision(scenario.context)
        scores.append(score_decision(scenario, 'DETERMINISTIC', 1, baseline,
                                     latency_ms=max(0, (clock() - start) * 1000)))
        if not live:
            continue
        for mode in ('INDEPENDENT', 'ASSISTED'):
            # Build both packets from the same frozen scenario, never from baseline output.
            packet = build_llm_evidence_packet(scenario.context, scenario.batch, EvidenceMode(mode))
            for trial in range(1, trials + 1):
                start = clock()
                try:
                    observation = proposer(packet, mode)
                    if not isinstance(observation, ModelObservation):
                        raise TypeError('proposer_must_return_ModelObservation')
                    if not isinstance(observation.decision, ParallelDecision):
                        raise TypeError('decision_must_be_ParallelDecision')
                    score = score_decision(scenario, mode, trial, observation.decision,
                                           latency_ms=max(0, (clock() - start) * 1000),
                                           input_tokens=observation.input_tokens,
                                           output_tokens=observation.output_tokens)
                    models[(scenario.scenario_id, mode, trial)] = observation.model or model
                except Exception as exc:
                    # Error type only; exception text may contain sensitive data.
                    diagnostics[(scenario.scenario_id, mode, trial)] = _diagnostic_code(exc)
                    score = score_decision(scenario, mode, trial, None,
                                           latency_ms=max(0, (clock() - start) * 1000),
                                           error_type=type(exc).__name__)
                scores.append(score)

    digest = hashlib.sha256(json.dumps(reviewer_manifest(), sort_keys=True,
                                       ensure_ascii=False).encode('utf-8')).hexdigest()
    score_tuple = tuple(scores)
    rows = [_safe_record(s, model=models.get((s.scenario_id, s.mode, s.trial)),
                         diagnostic_code=diagnostics.get((s.scenario_id, s.mode, s.trial)))
            for s in scores]
    return {
        'prompt_version': PROMPT_VERSION,
        'policy_evaluation_version': 'E.3.3d.4-hard-eligibility-v1',
        'benchmark_version': 'E.3.3d.1-synthetic-v1',
        'benchmark_manifest_sha256': digest,
        'label_status': 'PROPOSED_NOT_ADJUDICATED',
        'run_mode': 'LIVE_SHADOW' if live else 'OFFLINE_BASELINE',
        'model_requested': model if live else None,
        'llm_trials_per_scenario_per_mode': trials if live else 0,
        'scenario_count': len(scenarios),
        'planned_llm_calls': requested_calls if live else 0,
        'attempted_llm_calls': sum(s.mode != 'DETERMINISTIC' for s in scores),
        'summary': _mode_summary(score_tuple),
        'decisions': rows,
        'paired_comparison': _paired_comparison(rows),
        'limitations': [
            'Synthetic benchmark and proposed labels; results are exploratory, not adjudicated.',
            'Single-turn scoring does not measure actual customer satisfaction or full conversation efficiency.',
            'Question-quality averages are conditional on asking a question.',
            'Token counts are usage observations, not dollar costs.',
            'All LLM outputs are shadow-only; no customer-facing action is executed.',
        ],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description='E.3.3d.2 shadow-only comparison')
    parser.add_argument('--live', action='store_true', help='Explicitly permit paid LLM calls')
    parser.add_argument('--trials', type=int, default=3)
    parser.add_argument('--max-llm-calls', type=int, default=0,
                        help='Required explicit budget in live mode (25 scenarios x 2 modes x trials)')
    parser.add_argument('--model', default=os.getenv('MATTRESS_SHADOW_MODEL', 'gpt-4o-mini'))
    parser.add_argument('--scenario-id', action='append', default=[],
                        help='Select exact scenario ID; repeat for multiple')
    parser.add_argument('--output', type=Path, default=Path('benchmark_d2_results.json'))
    args = parser.parse_args(argv)
    scenarios = build_benchmark()
    if args.scenario_id:
        wanted = set(args.scenario_id)
        unknown = wanted - {s.scenario_id for s in scenarios}
        if unknown:
            parser.error('Unknown scenario ID(s): ' + ', '.join(sorted(unknown)))
        scenarios = tuple(s for s in scenarios if s.scenario_id in wanted)
    report = run_live_benchmark(scenarios=scenarios, trials=args.trials, live=args.live,
                                max_llm_calls=args.max_llm_calls, model=args.model)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + '\n')
    print(f"Wrote {args.output}: {report['scenario_count']} scenarios, "
          f"{report['attempted_llm_calls']} LLM attempts, mode={report['run_mode']}")


if __name__ == '__main__':
    main()
