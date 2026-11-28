"""Validate reconciled structured knowledge without authorizing publication."""
import argparse, copy, json
from collections import Counter
from pathlib import Path
from .structured_vocabulary import digest
from .structured_reconciliation import context, reconcile, require
from .structured_derivation import derive
from .structured_value_merge import unique

NAMES=('vocabulary_snapshot_reconciled_3b1.json','structured_reconciled_3b1.json','structured_reconciliation_report_3b1.json')
def finalize(inputs, accepted=None):
    # Full object equality, not merely counts or a selected subset of fields.
    replay=reconcile(*inputs)
    if accepted is not None:
        require(all(a==b for a,b in zip(replay,accepted)) and len(accepted)==3,'Reconciliation replay differs from accepted baseline')
    snap,source,report=replay
    d,s,m,r,p,c,w=inputs
    blocks,links,vendors,attrs=context(d,s,m,r,p,c)
    require(source['approved_vocabulary_sha256']==digest(snap) and report['result_sha256']==digest(source),'Lineage mismatch')
    rows=source['assessments']; ids={}; derived=[]
    for a in rows:
        sku,code=a['product_sku'],a['attribute_code']
        require(a['approval_status']=='PENDING_REVIEW','Unexpected assessment approval')
        require(a['status']==('KNOWN' if any(v['status']=='KNOWN' for v in a['values']) else 'UNKNOWN'),'Assessment status mismatch')
        for v in a['values']:
            i=v['value_id']; require(isinstance(i,str) and len(i)==64 and i not in ids,'Invalid or duplicate value ID')
            ids[i]=(sku,code,v)
            require(v['approval_status']=='PENDING_REVIEW','Unexpected value approval')
            require(v['status'] in {'KNOWN','PENDING_VOCABULARY_APPROVAL','REVIEW_REQUIRED'},'Invalid value status')
            require((v['value'] is not None)==(v['status']=='KNOWN'),'Value/status mismatch')
            require(v.get('evidence') and all(e.get('id') in blocks and sku in links[e['id']] and e.get('quote') for e in v['evidence']),'Missing or inapplicable evidence reference')
            if attrs[code]['assessment']=='derived': derived.append((sku,code,v))
    for sku,code,v in derived:
        deps=v['dependency_value_ids']; require(deps and len(deps)==len(set(deps)),'Invalid dependencies')
        require(v['phase']=='DERIVED' and v['status']=='KNOWN' and v['value_id']==digest(['derived-value-v1',sku,code,v['value'],sorted(deps)]),'Invalid derived identity')
        require(all(i in ids and ids[i][0]==sku and ids[i][1] in attrs[code]['dependencies'] and ids[i][2]['status']=='KNOWN' for i in deps),'Invalid dependency scope')
    history=source['vocabulary_request_history']; require(len({q['request_id'] for q in history})==len(history) and {q['request_id'] for q in history}=={q['request_id'] for q in d['vocabulary_requests']},'Request history mismatch')
    result=copy.deepcopy(source); result.update(stage='STRUCTURED_FINALIZED_V1',finalization_status='VALIDATED_DRAFT',parent_dataset_sha256=digest(source),parent_report_sha256=digest(report),finalization_manifest_sha256=digest(m))
    summary=dict(products=len(vendors),attributes=len(attrs),assessments=len(rows),statuses=dict(Counter(a['status'] for a in rows)),value_statuses=dict(Counter(v['status'] for _,_,v in ids.values())),unique_value_ids=len(ids),derived_values=len(derived),dependency_references=sum(len(v['dependency_value_ids']) for _,_,v in derived),vocabulary_requests_accounted=len(history),llm_calls=0)
    return result,dict(stage='STRUCTURED_FINALIZED_V1',status='VALIDATED_DRAFT',result_sha256=digest(result),approved_vocabulary_sha256=digest(snap),summary=summary,exact_replay=accepted is not None,limitations=['Structural and replay validation, not independent PDF fact verification.','Publication approval remains pending.'])

def load_run(root,snapshot):
    load=lambda p:json.loads(p.read_text(encoding='utf-8'))
    return [load(root/'structured_extraction_revised.json'),load(snapshot),*[load(root/n) for n in ('approved.json','representation.json','representation_report.json','specification_discovery.json','vocabulary_review.json')]], [load(root/n) for n in NAMES]

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--run-dir',required=True,type=Path); p.add_argument('--snapshot',required=True,type=Path); a=p.parse_args()
    paths=[a.run_dir/n for n in ('structured_finalized.json','structured_finalization_report.json')]; require(not any(p.exists() for p in paths),'Output already exists')
    result,report=finalize(*load_run(a.run_dir,a.snapshot))
    for path,obj in zip(paths,(result,report)):
        with path.open('x',encoding='utf-8') as f: json.dump(obj,f,ensure_ascii=False,indent=2); f.write('\n')
    print(json.dumps(report['summary'],indent=2))
if __name__=='__main__': main()
