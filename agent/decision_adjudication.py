"""E.3.3e: blinded human review worksheet, never self-adjudicates."""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from agent.decision_benchmark import benchmark_cases, reviewer_manifest, build_benchmark
from agent.independent_llm_evidence import summarize_catalog_evidence


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build_review_sheet(report: dict) -> dict:
    """Group repeated trials into one scenario review; anonymize mode identity.

    Reviewers see user situation, proposed labels and distinct actions, not
    the source model, model rationale, deterministic scores, or aggregate results.
    """
    cases = {c.case_id: c for c in benchmark_cases()}
    scenarios = {s.scenario_id: s for s in build_benchmark()}
    grouped = defaultdict(set)
    for row in report.get('decisions', []):
        if row.get('action') and row['scenario_id'] in cases:
            grouped[row['scenario_id']].add((row['action'], row.get('question_target')))
    sheet = []
    for sid in sorted(grouped):
        case = cases[sid]
        options = sorted(grouped[sid], key=lambda x: (x[0], x[1] or ''))
        if len(options) < 2:
            continue
        sheet.append({'scenario_id': sid, 'customer_message': case.customer_message,
                      'intent': case.intent, 'known_requirements': case.requirements,
                      'declined_targets': list(case.declined_targets),
                      'catalog_fixture': case.catalog_fixture,
                      'catalog_evidence': summarize_catalog_evidence(scenarios[sid].batch)
                          if scenarios[sid].batch is not None else None,
                      'proposed_acceptable_actions': list(case.acceptable_actions),
                      'proposed_preferred_targets': list(case.preferred_targets),
                      'proposed_acceptable_targets': list(case.acceptable_targets),
                      'candidate_decisions': [
                          {'option': f'OPTION_{i+1}', 'action': a, 'question_target': t}
                          for i, (a,t) in enumerate(options)],
                      'reviewer_acceptable_actions': None,
                      'reviewer_preferred_question_targets': None,
                      'reviewer_acceptable_question_targets': None,
                      'reviewer_notes': '', 'review_status': 'PENDING'})
    return {'review_version': 'E.3.3e-blinded-review-v1',
            'source_manifest_sha256': report.get('benchmark_manifest_sha256'),
            'canonical_manifest_sha256': _sha(reviewer_manifest()),
            'review_status': 'PENDING_HUMAN_ADJUDICATION',
            'scenario_count': len(sheet), 'scenarios': sheet,
            'notes': ['Labels are proposed and editable by a human reviewer.',
                      'Do not use a model decision as a gold label.',
                      'No model identities, rationales or scores are included.',
                      'Do not infer catalog product attributes from fixture names.',
                      'Reviewers should inspect catalog_evidence before final adjudication.']}


def validate_review_sheet(sheet: dict) -> dict:
    """Validate completed reviews without silently modifying benchmark labels."""
    errors = []
    if sheet.get('review_version') != 'E.3.3e-blinded-review-v1':
        errors.append('unknown_review_version')
    if sheet.get('canonical_manifest_sha256') != _sha(reviewer_manifest()):
        errors.append('manifest_mismatch')
    if sheet.get('source_manifest_sha256') != _sha(reviewer_manifest()):
        errors.append('source_manifest_mismatch')
    valid_actions = {'ASK_QUESTION','PROVIDE_GUIDANCE','NEED_CATALOG','CLARIFY_REQUEST',
                     'SHOW_PROVISIONAL','AWAITING_INFORMATION','NEED_DELIVERY_CLARIFICATION',
                     'EXPLAIN_AND_NEGOTIATE','INVALID_DELIVERY_LOCATION'}
    seen = set()
    for row in sheet.get('scenarios', []):
        sid = row.get('scenario_id')
        if sid in seen:
            errors.append('duplicate_scenario_id:'+str(sid))
        seen.add(sid)
        if row.get('review_status') != 'ADJUDICATED':
            continue
        actions = row.get('reviewer_acceptable_actions')
        if not isinstance(actions, list) or not actions or not set(actions) <= valid_actions:
            errors.append('invalid_acceptable_actions:'+str(sid))
        for field in ('reviewer_preferred_question_targets','reviewer_acceptable_question_targets'):
            targets = row.get(field)
            if not isinstance(targets, list) or any(not isinstance(t,str) or not t for t in targets):
                errors.append('invalid_'+field+':'+str(sid))
    return {'valid': not errors, 'errors': errors,
            'adjudicated_count': sum(r.get('review_status')=='ADJUDICATED' for r in sheet.get('scenarios', [])),
            'pending_count': sum(r.get('review_status')!='ADJUDICATED' for r in sheet.get('scenarios', []))}


def main(argv=None):
    p = argparse.ArgumentParser(description='Blinded reviewer worksheet; no model calls')
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, default=Path('e33e_adjudication.json'))
    p.add_argument('--validate', action='store_true', help='Validate existing completed worksheet instead of generating')
    args = p.parse_args(argv)
    inp = json.loads(args.input.read_text())
    result = validate_review_sheet(inp) if args.validate else build_review_sheet(inp)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False)+'\n')
    print(f'Wrote {args.output}')
    if args.validate and not result['valid']:
        p.exit(2, 'Review validation failed\n')

if __name__ == '__main__':
    main()
