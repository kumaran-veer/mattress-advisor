"""Stage 1B: explicit, offline approval of reconciled page applicability."""
import argparse, copy, json, hashlib
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
from .manifest_validation import validate

def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def load(p): return json.loads(p.read_text())
def write(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x') as f: json.dump(x,f,indent=2,ensure_ascii=False)
def require(ok,msg):
    if not ok: raise ValueError(msg)
def key(p): return (p['document_id'],p['page'])
def check(draft,report):
    require(draft['status']=='DRAFT' and draft['reconciliation_version']==1,'Expected reconciled draft')
    require(report['stage']=='1A.3' and report['corpus_sha256']==digest(draft) and report['pages']==[{k:v for k,v in p.items() if k!='audit'} for p in draft['pages']],'Report mismatch')
    docs={d['document_id']:d for d in draft['documents']}
    require(len(docs)==len(draft['documents']),'Duplicate documents')
    keys=[key(p) for p in draft['pages']]
    require(len(keys)==len(set(keys)) and set(keys)=={(i,n) for i,d in docs.items() for n in range(1,d['pages']+1)},'Page accounting mismatch')
    for p in draft['pages']:
        d=docs[p['document_id']]; regs={r['product_sku']:r for r in d['registrations']}
        require(p['filename']==d['file'] and p['vendor_id']==d['vendor_id'] and p['review_status']=='PENDING_REVIEW','Page identity mismatch')
        links=p['associations']; require(len({a['product_sku'] for a in links})==len(links),'Duplicate association')
        require(all(a['product_sku'] in regs and all(a.get(k)==v for k,v in regs[a['product_sku']].items()) for a in links),'Invalid association')
        require(not p['undeclared_models'],'Undeclared model: reconcile first')
        if p['issues']:
            allowed={'SHARED_APPLICABILITY_REVIEW_REQUIRED','DECORATIVE_EXCLUSION_REVIEW_REQUIRED','EVIDENCE_REVIEW_REQUIRED','MODEL_HEADING_REVIEW_REQUIRED','MODEL_SCOPE_CONFLICT','MULTI_MODEL_SCOPE_CONFLICT','COLLECTION_SCOPE_CONFLICT','EXCLUSION_REVIEW_REQUIRED','UNRESOLVED_APPLICABILITY'}
            require(set(p['issues'])<=allowed and p['scope'] in ('MODEL','MULTI_MODEL','COLLECTION','IGNORE','REVIEW_REQUIRED'),f"Unsupported exception: {p['filename']} page {p['page']}: {p['issues']}")
            require(p['status']=='REVIEW_REQUIRED','Invalid exception status')
        else: require(p['status']=='LOCALIZED' and p['scope'] in ('MODEL','MULTI_MODEL') and bool(links),'Unexpected clean page')
    return docs

def prepare(draft,report):
    docs=check(draft,report); rows=[]; clean=[]
    for p in draft['pages']:
        d=docs[p['document_id']]; base=dict(document_id=p['document_id'],filename=p['filename'],vendor_id=p['vendor_id'],page=p['page'],document_sha256=d['sha256'],scope=p['scope'],reason=p['reason'],associations=p['associations'])
        if not p['issues']: clean.append(base); continue
        rows.append(dict(base,issues=p['issues'],allowed_product_skus=[r['product_sku'] for r in d['registrations']],proposed_decision='APPROVE_EXCLUSION' if p['scope']=='IGNORE' else 'APPROVE_APPLICABILITY',decision='DEFER',approved_product_skus=[],rationale='',reconciliation_audit=p['reconciliation_audit']))
    return dict(worksheet_version=1,draft_sha256=digest(draft),report_sha256=digest(report),reviewer='',confirm_review=False,clean_pages=clean,decisions=rows)

def approve(draft,report,review,source,pdf_dir):
    expected=prepare(draft,report); docs=check(draft,report)
    require(digest(source)==draft['source_manifest_sha256'],'Source manifest mismatch')
    v=validate(source,pdf_dir); require(v['status']=='PASSED',str(v['errors']))
    actual={digest([d['vendor_id'],d['sha256']]):dict(d,document_id=digest([d['vendor_id'],d['sha256']]),registrations=[r for r in v['product_inventory'] if r['file']==d['file'] and r['vendor_id']==d['vendor_id']]) for d in v['document_inventory']}
    require(actual==docs,'PDF or registration mismatch')
    require(isinstance(review.get('reviewer'),str) and review['reviewer'].strip() and review.get('confirm_review') is True,'Explicit reviewer confirmation required')
    require(all(review.get(k)==expected[k] for k in ('worksheet_version','draft_sha256','report_sha256','clean_pages')),'Worksheet metadata changed')
    decisions=review['decisions']; lookup={key(r):r for r in decisions}; exp={key(r):r for r in expected['decisions']}
    require(len(lookup)==len(decisions) and set(lookup)==set(exp),'Missing, duplicate or unexpected decisions')
    out=copy.deepcopy(draft); covered=set()
    for p in out['pages']:
        d=docs[p['document_id']]; regs={r['product_sku']:r for r in d['registrations']}
        if p['issues']:
            r=lookup[key(p)]; e=exp[key(p)]
            require({k:v for k,v in r.items() if k not in ('decision','approved_product_skus','rationale')}=={k:v for k,v in e.items() if k not in ('decision','approved_product_skus','rationale')},'Review evidence changed')
            require(isinstance(r['rationale'],str) and r['rationale'].strip(),'Human rationale required')
            sk=r['approved_product_skus']; require(isinstance(sk,list) and all(isinstance(s,str) for s in sk) and len(set(sk))==len(sk) and set(sk)<=set(regs),'Invalid approved SKU list')
            decision=r['decision']; old={a['product_sku']:a for a in p['associations']}
            if decision=='APPROVE_EXCLUSION': require(p['scope']=='IGNORE' and not sk,'Invalid exclusion')
            elif decision=='REJECT': require(not sk,'Rejected page cannot have SKUs')
            elif decision in ('APPROVE_APPLICABILITY','MODIFY_APPLICABILITY'):
                require(bool(sk),'Approved page requires SKUs')
                require(decision!='APPROVE_APPLICABILITY' or set(sk)==set(old),'Use MODIFY_APPLICABILITY to change scope')
                require(p['scope']!='IGNORE','Reclassify decorative page through reconciliation first')
                require(decision=='MODIFY_APPLICABILITY' or not set(p['issues'])-{'SHARED_APPLICABILITY_REVIEW_REQUIRED'},'Explicit modification required for conflicting evidence or scope')
                if p['scope']=='COLLECTION':
                    require(len({regs[s]['collection_name'] for s in sk})==1 and regs[sk[0]]['collection_name'] is not None,'Invalid collection scope')
                elif p['content_type']=='PRODUCT_SPECIFICATION':
                    p['scope']='MODEL' if len(sk)==1 else 'MULTI_MODEL'
                else:
                    require(p['scope']=='MULTI_MODEL' and len(sk)>=2,'Unsupported scope correction: reconcile first')
            else: raise ValueError('Deferred or unsupported decision blocks approval')
            p['human_review']=copy.deepcopy(r); p['resolved_issues']=p['issues']; p['issues']=[]
            p['associations']=[old[s] if s in old else dict(regs[s],evidence=r['rationale'],evidence_status='HUMAN_REVIEW') for s in sk]
            if not sk: p['scope']='IGNORE'
            p['review_status']='APPROVED' if sk else 'EXCLUDED'
        else: p['review_status']='APPROVED'; p['human_review']={'decision':'CORPUS_CONFIRMATION','reviewer':review['reviewer']}
        p['status']=p['review_status']
        if p['review_status']=='APPROVED' and p['scope'] in ('MODEL','MULTI_MODEL'): covered.update((p['document_id'],a['product_sku']) for a in p['associations'])
    require(covered=={(i,r['product_sku']) for i,d in docs.items() for r in d['registrations']},'Missing model-specific coverage')
    out.update(status='APPROVED',approval_version=1,approval=dict(draft_sha256=digest(draft),report_sha256=digest(report),review_sha256=digest(review),reviewer=review['reviewer'],approved_at=datetime.now(timezone.utc).isoformat()))
    return out

def main():
    p=argparse.ArgumentParser(); p.add_argument('action',choices=['prepare','approve'])
    for n in ('manifest','report','review'): p.add_argument('--'+n,type=Path,required=True)
    for n in ('source-manifest','pdf-dir','output'): p.add_argument('--'+n,type=Path)
    a=p.parse_args(); draft=load(a.manifest); report=load(a.report)
    if a.action=='prepare':
        w=prepare(draft,report); write(a.review,w); print(dict(status='PENDING_REVIEW',clean_pages=len(w['clean_pages']),exceptions=len(w['decisions'])))
    else:
        if not all((a.source_manifest,a.pdf_dir,a.output)): p.error('approve requires --source-manifest --pdf-dir --output')
        out=approve(draft,report,load(a.review),load(a.source_manifest),a.pdf_dir); write(a.output,out); print(dict(status=out['status'],pages=dict(Counter(p['review_status'] for p in out['pages'])),products=len({r['product_sku'] for d in out['documents'] for r in d['registrations']})))
if __name__=='__main__': main()
