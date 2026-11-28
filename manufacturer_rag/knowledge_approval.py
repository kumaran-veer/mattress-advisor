import argparse, copy, hashlib, json
from collections import Counter
from pathlib import Path

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def require(ok,msg):
    if not ok: raise ValueError(msg)

def run(d,w,r,s):
    require(digest(d)==r['draft_sha256']==w['draft_sha256'],'Draft mismatch')
    require(digest(s)==w['structured_dataset_sha256']==d['input_sha256']['structured'],'Structured mismatch')
    require(w.get('structured_approval')=='APPROVED_ELIGIBLE_VALUES' and bool(w.get('approval_basis','').strip()),'Explicit structured approval required')
    pending=copy.deepcopy(w)
    for key in ('approval_basis','approval_version'): pending.pop(key,None)
    pending.update(status='PENDING_REVIEW',structured_approval='PENDING_REVIEW')
    for g in pending['groups']: g.update(decision='PENDING_REVIEW',excluded_chunk_ids=[],review_notes='')
    require(digest(pending)==r['worksheet_sha256'],'Worksheet metadata changed')
    d,w,s=copy.deepcopy((d,w,s))
    chunks={c['chunk_id']:c for c in d['chunks']}
    require(len(chunks)==len(d['chunks']),'Duplicate chunks')
    candidates={i for i,c in chunks.items() if c['publication_disposition']=='RETRIEVAL_CANDIDATE'}
    ids=[i for g in w['groups'] for i in g['chunk_ids']]
    require(len(ids)==len(set(ids)) and set(ids)==candidates,'Group coverage')
    held=set()
    for g in w['groups']:
        require(all(set(chunks[i]['candidate_product_skus'])==set(g['product_skus']) for i in g['chunk_ids']),'Group scope')
        excluded=set(g['excluded_chunk_ids'])
        require(excluded<=set(g['chunk_ids']),'Invalid exclusion')
        require(g['decision']==('APPROVED_WITH_EXCLUSIONS' if excluded else 'APPROVED'),'Explicit group approval required')
        require(not excluded or bool(g['review_notes'].strip()),'Exclusion rationale required')
        held.update(excluded)
    approved=candidates-held
    for i,c in chunks.items():
        require(c['restricted'] and c['retrieval_content'] is None,'Premature authorization')
        c['approval_status']='APPROVED' if i in approved else ('PENDING_REVIEW' if i in held else 'EXCLUDED')
        c['restricted']=i not in approved
        if i in approved: c['retrieval_content']=copy.deepcopy(c['source_content'])
    for a in d['applicability']:
        c=chunks[a['chunk_id']]; a['approval_status']=c['approval_status']; a['restricted']=c['restricted']
    values={v['value_id']:v for a in s['assessments'] for v in a['values']}
    require(len(values)==sum(len(a['values']) for a in s['assessments']),'Duplicate value IDs')
    eligible={i for i,v in values.items() if v['status']=='KNOWN' and v.get('value') is not None and v.get('evidence') and not v.get('dependency_value_ids')}
    while True:
        add={i for i,v in values.items() if v['status']=='KNOWN' and v.get('value') is not None and v.get('evidence') and v.get('dependency_value_ids') and set(v['dependency_value_ids'])<=eligible}-eligible
        if not add: break
        eligible.update(add)
    for a in s['assessments']:
        for v in a['values']:
            v['approval_status']='APPROVED' if v['value_id'] in eligible else 'PENDING_REVIEW'
        a['approval_status']='APPROVED' if a['status']=='UNKNOWN' or any(v['approval_status']=='APPROVED' for v in a['values']) else 'PENDING_REVIEW'
    w.update(status='APPROVED_WITH_EXCLUSIONS',structured_approval='APPROVED_ELIGIBLE_VALUES',approval_version=1)
    d.update(stage='2D',status='APPROVED_WITH_EXCLUSIONS',approval_sha256=digest(w),approval_version=1)
    s.update(stage='2D',status='APPROVED_ELIGIBLE_VALUES',approval_sha256=digest(w),approval_version=1,parent_h37_sha256=w['structured_dataset_sha256'])
    report=dict(stage='2D',semantic_sha256=digest(d),structured_sha256=digest(s),approval_sha256=digest(w),approved_chunks=len(approved),held_chunks=len(held),metadata_chunks=len(chunks)-len(candidates),approved_associations=sum(not a['restricted'] for a in d['applicability']),approved_values=len(eligible),restricted_values=len(values)-len(eligible),assessments=dict(Counter(a['status'] for a in s['assessments'])),llm_calls=0)
    return d,s,w,report

def main():
    p=argparse.ArgumentParser()
    for k in ['draft','worksheet','review','structured','semantic-output','structured-output','approval-output','report']: p.add_argument('--'+k,required=True,type=Path)
    a=p.parse_args(); outputs=[a.semantic_output,a.structured_output,a.approval_output,a.report]
    require(len(set(x.resolve() for x in outputs))==4 and not any(x.exists() for x in outputs),'Output collision')
    result=run(*(json.loads(x.read_text()) for x in [a.draft,a.worksheet,a.review,a.structured]))
    for path,obj in zip(outputs,result):
        with path.open('x') as f: json.dump(obj,f,ensure_ascii=False,indent=2)
    print(json.dumps(result[-1],indent=2))
if __name__=='__main__': main()
