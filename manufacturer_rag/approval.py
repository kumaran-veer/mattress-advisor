"""Offline human review; no LLM or database calls."""
import argparse, copy, hashlib, json
from pathlib import Path
from datetime import datetime, timezone
from .discovery import review_manifest

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def load(path): return json.loads(path.read_text())
def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as f: json.dump(obj,f,indent=2,ensure_ascii=False)

def worksheet(draft):
    if draft.get('review_status')!='DRAFT' or draft.get('content_policy_version')!=1: raise ValueError('Expected content-policy draft')
    return dict(draft_sha256=digest(draft),reviewer='',confirm_review=False,decisions=[dict(vendor_id=d['vendor_id'],document=d['file'],document_sha256=d['content_sha256'],page=r['page'],issues=r['issues'],candidate_models=r.get('applicability',{}).get('candidate_models',[]),decision='DEFER',approved_models=[],rationale='') for d in draft['documents'] for r in d['discovered_pages'] if r.get('issues') or r['scope']=='UNCERTAIN'])

def approve(draft,review,pdf_dir):
    expected=worksheet(draft)
    if review.get('draft_sha256')!=expected['draft_sha256']: raise ValueError('Review does not match draft')
    if not str(review.get('reviewer','')).strip() or review.get('confirm_review') is not True: raise ValueError('Reviewer and explicit confirmation required')
    def key(r): return (r['vendor_id'],r['document'],r['page'])
    decisions=review['decisions']; lookup={key(r):r for r in decisions}
    if len(lookup)!=len(decisions) or set(lookup)!={key(r) for r in expected['decisions']}: raise ValueError('Missing, duplicate or unexpected review decisions')
    out=copy.deepcopy(draft)
    for d in out['documents']:
        if Path(d['file']).name!=d['file'] or d['vendor_id']!=d['manufacturer']: raise ValueError('Invalid document identity')
        models={s['model'] for s in d['sections'] if s['scope']=='MODEL' and s['validation_status']=='VALIDATED' and not s['issues']}
        for r in d['discovered_pages']:
            if not r.get('issues') and r['scope']!='UNCERTAIN': continue
            dec=lookup[(d['vendor_id'],d['file'],r['page'])]
            if dec.get('document_sha256')!=d['content_sha256'] or not str(dec.get('rationale','')).strip(): raise ValueError('Source checksum and rationale required')
            if r['issues']!=['SHARED_EVIDENCE_REVIEW_REQUIRED'] or r.get('content_type')!='SHARED_TECHNOLOGY': raise ValueError('Unsupported exception; correct discovery separately')
            if dec['decision'] not in ('APPROVE_APPLICABILITY','MODIFY_APPLICABILITY','REJECT','DEFER'): raise ValueError('Unknown decision')
            if dec['decision']=='DEFER': raise ValueError('Deferred review blocks approval')
            approved=dec['approved_models']
            if not isinstance(approved,list) or len(set(approved))!=len(approved) or not set(approved)<=models: raise ValueError('Invalid approved model list')
            if dec['decision']=='REJECT':
                if approved: raise ValueError('Rejected evidence cannot have models')
            elif not approved: raise ValueError('Approved evidence requires models')
            if dec['decision']=='APPROVE_APPLICABILITY' and set(approved)!=set(r['applicability']['candidate_models']): raise ValueError('Use MODIFY_APPLICABILITY to change candidates')
            s=next(s for s in d['sections'] if s['page']==r['page'])
            for item in (r,s):
                item['human_review']=copy.deepcopy(dec); item['issues']=[]
            s['validation_status']='VALIDATED' if approved else 'REJECTED_BY_REVIEWER'
    out['review_status']='APPROVED'; out['approval']={'draft_sha256':digest(draft),'review_sha256':digest(review),'reviewer':review['reviewer'],'approved_at':datetime.now(timezone.utc).isoformat()}
    review_manifest(out,pdf_dir)
    return out

def main():
    p=argparse.ArgumentParser(); p.add_argument('action',choices=['worksheet','approve']); p.add_argument('--manifest',type=Path,required=True); p.add_argument('--review',type=Path,required=True); p.add_argument('--pdf-dir',type=Path); p.add_argument('--output',type=Path); a=p.parse_args(); draft=load(a.manifest)
    if a.action=='worksheet': write(a.review,worksheet(draft)); print('Review worksheet:',a.review)
    else:
        if not a.pdf_dir or not a.output: p.error('approve requires --pdf-dir and --output')
        write(a.output,approve(draft,load(a.review),a.pdf_dir)); print('Approved manifest:',a.output)
if __name__=='__main__': main()
