"""Stage 1A.3: offline reconciliation, preserving draft and prior review provenance."""
import argparse, copy, re, unicodedata
from pathlib import Path
from collections import Counter
from .approval import load, write, digest
from .manifest_validation import validate

def norm(s): return ' '.join(unicodedata.normalize('NFC',s).casefold().split())
def heading_match(model, evidence):
    # Only allow spacing at an ASCII letter/digit boundary, never superscript folding.
    m=re.fullmatch(r'([A-Za-z]+)([0-9]+)',model)
    if not m: return False
    return bool(re.fullmatch(r'(?:[\w-]+\s+)*'+re.escape(m[1])+r'\s+'+re.escape(m[2])+r'(?:\s+(?:firm|plush|medium|soft|mattress|tight top|eurotop))*',evidence.strip(),re.I|re.ASCII)) and not re.search(r'\b(?:foam|latex|gel|coil|fiber|fibre)\b',evidence,re.I)

def require(ok,msg):
    if not ok: raise ValueError(msg)

def run(source, corpus, report, prior, draft, review, pdf_dir):
    import pymupdf
    v=validate(source,pdf_dir)
    require(v['status']=='PASSED',str(v['errors']))
    require(corpus['status']=='DRAFT' and corpus['localization_version']==1 and corpus['source_manifest_sha256']==digest(source),'Manifest/corpus mismatch')
    require(report['corpus_sha256']==digest(corpus) and report['pages']==[{k:x for k,x in p.items() if k!='audit'} for p in corpus['pages']],'Report/corpus mismatch')
    require(all(x is None for x in (prior,draft,review)) or all(x is not None for x in (prior,draft,review)),"Supply all prior inputs or none")
    if prior is not None:
        require(prior['review_status']=='APPROVED' and prior['approval']['draft_sha256']==digest(draft) and prior['approval']['review_sha256']==digest(review) and review['confirm_review'] is True,'Prior approval provenance mismatch')
        require(prior['approval']['reviewer']==review['reviewer'],'Prior reviewer mismatch')
    docs={d['document_id']:d for d in corpus['documents']}
    expected={digest([d['vendor_id'],d['sha256']]):dict(d,document_id=digest([d['vendor_id'],d['sha256']]),registrations=[r for r in v['product_inventory'] if r['file']==d['file'] and r['vendor_id']==d['vendor_id']]) for d in v['document_inventory']}
    require(len(docs)==len(corpus['documents']) and docs==expected,'Document or registration mismatch')
    keys=[(p['document_id'],p['page']) for p in corpus['pages']]
    require(len(keys)==len(set(keys)) and set(keys)=={(k,i) for k,d in docs.items() for i in range(1,d['pages']+1)},'Page accounting mismatch')
    out=copy.deepcopy(corpus); changes=[]; located=set()
    for p in out['pages']:
        d=docs[p['document_id']]; regs={r['product_sku']:r for r in d['registrations']}
        require(p['filename']==d['file'] and p['vendor_id']==d['vendor_id'] and p['review_status']=='PENDING_REVIEW','Page identity/status mismatch')
        links=p['associations']; require(len({a['product_sku'] for a in links})==len(links),'Duplicate associations')
        for a in links:
            require(a['product_sku'] in regs and all(a.get(k)==x for k,x in regs[a['product_sku']].items()),'Invalid association')
        p['reconciliation_audit']=[]
        def record(kind,**details):
            event=dict(kind=kind,**details); p['reconciliation_audit'].append(event); changes.append(dict(filename=p['filename'],page=p['page'],**event))
        if p['scope']=='MODEL' and len(links)==1 and p['issues']==['MODEL_HEADING_REVIEW_REQUIRED']:
            a=links[0]
            with pymupdf.open(pdf_dir/d['file']) as pdf: raw=pdf[p['page']-1].get_text(sort=True)
            if a['evidence_status']=='NATIVE_TEXT_MATCH' and norm(a['evidence']) in norm(raw) and heading_match(a['model'],a['evidence']):
                p['issues']=[]; p['status']='LOCALIZED'; record('SPACING_NORMALIZED',model=a['model'],evidence=a['evidence'])
        if prior is not None and p['scope']=='COLLECTION' and p['content_type']=='SHARED_TECHNOLOGY':
            old=[x for x in prior['documents'] if x['vendor_id']==d['vendor_id'] and x['file']==d['file'] and x['content_sha256']==d['sha256']]
            if len(old)==1:
                rows=[x for x in old[0]['discovered_pages'] if x['page']==p['page'] and x.get('content_type')=='SHARED_TECHNOLOGY']
                if len(rows)==1:
                    h=rows[0].get('human_review',{}); names=h.get('approved_models',[])
                    candidates=[r for r in regs.values() if r['model'] in names and r['collection_name']==rows[0]['collection']]
                    if h.get('decision') in ('APPROVE_APPLICABILITY','MODIFY_APPLICABILITY') and h in review['decisions'] and h.get('document_sha256')==d['sha256'] and len(candidates)==len(set(names)) and candidates:
                        # Prior human decision establishes page scope, not individual feature applicability.
                        before=[a['product_sku'] for a in links]; supporting=[]
                        for r in candidates:
                            for q in corpus['pages']:
                                if q['document_id']==p['document_id'] and q['scope']=='MODEL' and any(a['product_sku']==r['product_sku'] for a in q['associations']):
                                    supporting.append(dict(product_sku=r['product_sku'],page=q['page'],heading=q['associations'][0]['evidence']))
                        if {x['product_sku'] for x in supporting}=={r['product_sku'] for r in candidates}:
                            p['associations']=[dict(r,evidence=h['rationale'],evidence_status='PRIOR_HUMAN_REVIEW') for r in candidates]
                            record('PRIOR_SHARED_SCOPE_PROPOSED',before=before,after=[r['product_sku'] for r in candidates],prior_decision=h,supporting_model_pages=supporting,prior_approval_sha256=digest(prior))
        if p['scope'] in ('MODEL','MULTI_MODEL') and not p['issues']:
            located.update((p['document_id'],a['product_sku']) for a in p['associations'])
    missing=[r for k,d in docs.items() for r in d['registrations'] if (k,r['product_sku']) not in located]
    out.update(reconciliation_version=1,localization_sha256=digest(corpus),prior_approval_sha256=digest(prior) if prior is not None else None)
    result=dict(status='DRAFT',stage='1A.3',pages_accounted=len(keys),clean_model_registrations=len(located),missing_clean_registrations=missing,pages_requiring_review=sum(bool(p['issues']) for p in out['pages']),changes=changes,scope_counts=dict(Counter(p['scope'] for p in out['pages'])),llm_calls=0,corpus_sha256=digest(out),pages=[{k:x for k,x in p.items() if k!='audit'} for p in out['pages']])
    return out,result

def main():
    p=argparse.ArgumentParser()
    for name in ('manifest','localization','localization-report','prior-approved','prior-draft','prior-review','pdf-dir','output','report'): p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    if a.output.exists() or a.report.exists() or a.output.resolve()==a.report.resolve(): p.error('Use distinct new output paths')
    out,report=run(load(a.manifest),load(a.localization),load(a.localization_report),load(a.prior_approved),load(a.prior_draft),load(a.prior_review),a.pdf_dir)
    write(a.output,out); write(a.report,report)
    print({k:v for k,v in report.items() if k not in ('pages','changes','corpus_sha256')}); print('Changes:',len(report['changes']))
if __name__=='__main__': main()
