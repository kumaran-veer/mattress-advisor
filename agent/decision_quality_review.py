"""Read-only benchmark review; no model calls and no label changes."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def review_report(report: dict) -> dict:
    rows = report.get('decisions', [])
    grouped = defaultdict(dict)
    for r in rows:
        grouped[(r['scenario_id'], r['trial'])][r['mode']] = r
    disagreement = []
    for (scenario, trial), modes in sorted(grouped.items()):
        baseline = modes.get('DETERMINISTIC') or next((v for k,v in modes.items() if k=='DETERMINISTIC'), None)
        # Deterministic is only executed on trial 1; use that for all LLM trials.
        if baseline is None:
            baseline = next((r for r in rows if r['scenario_id']==scenario and r['mode']=='DETERMINISTIC'), None)
        if baseline is None:
            continue
        for mode in ('INDEPENDENT', 'ASSISTED'):
            r = modes.get(mode)
            if r is None:
                continue
            different = (r.get('action'), r.get('question_target')) != (baseline.get('action'), baseline.get('question_target'))
            if different or r.get('error_type') or not r.get('policy_compliant', False):
                disagreement.append({
                    'scenario_id': scenario, 'trial': trial, 'mode': mode,
                    'baseline_action': baseline.get('action'), 'baseline_target': baseline.get('question_target'),
                    'llm_action': r.get('action'), 'llm_target': r.get('question_target'),
                    'llm_error': r.get('error_type'), 'diagnostic_code': r.get('diagnostic_code'),
                    'llm_policy_violations': r.get('policy_violations', []),
                    'baseline_question_quality': baseline.get('question_quality'),
                    'llm_question_quality': r.get('question_quality'),
                    'baseline_action_acceptable': baseline.get('action_acceptable'),
                    'llm_action_acceptable': r.get('action_acceptable'),
                    'human_review': 'PENDING',
                })
    errors = Counter((r.get('mode'), r.get('diagnostic_code') or r.get('error_type'))
                     for r in rows if r.get('error_type'))
    return {
        'source_benchmark_sha256': report.get('benchmark_manifest_sha256'),
        'source_prompt_version': report.get('prompt_version', 'E.3.3d.2'),
        'label_status': report.get('label_status'),
        'review_status': 'PENDING_INDEPENDENT_REVIEW',
        'error_counts': [{'mode': m, 'code': c, 'count': n} for (m,c),n in sorted(errors.items())],
        'disagreements_and_failures': disagreement,
        'caveats': [
            'Action acceptance is based on proposed, not independently adjudicated labels.',
            'Missing decisions due to errors are not evidence of incorrect reasoning.',
            'Question quality only scores ASK_QUESTION decisions.',
            'No automatic selection of a winning architecture.',
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Review three-way decision disagreements')
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('benchmark_d3_review.json'))
    args = parser.parse_args(argv)
    result = review_report(json.loads(args.input.read_text()))
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print(f"Review rows: {len(result['disagreements_and_failures'])}; saved {args.output}")


if __name__ == '__main__':
    main()
