"""Fresh source ingestion entry point; no historical experiment inputs required."""
import argparse, hashlib, json
from pathlib import Path
from collections import Counter
from .approval import load, write, digest
from . import localization, reconciliation, approval_v4, representation_v4 as rep
from .manifest_validation import validate


def plan(approved, source, pdf_dir):
    v=validate(source,pdf_dir)
    rep.require(v['status']=='PASSED',str(v['errors']))
    rep.require(approved['status']=='APPROVED' and approved['source_manifest_sha256']==digest(source),'Approval mismatch')
    docs={digest([d['vendor_id'],d['sha256']]):dict(d,document_id=digest([d['vendor_id'],d['sha256']]),registrations=[r for r in v['product_inventory'] if r['file']==d['file']]) for d in v['document_inventory']}
    rep.require(len(approved['documents'])==len(docs) and {d['document_id']:d for d in approved['documents']}==docs,'Document mismatch')
    expected={(i,n) for i,d in docs.items() for n in range(1,d['pages']+1)}
    rep.require(len(approved['pages'])==len(expected) and {rep.key(p) for p in approved['pages']}==expected,'Page accounting mismatch')
    products={}; pages=[]; excluded=[]; covered=set()
    for p in approved['pages']:
        d=docs[p['document_id']]; regs={r['product_sku']:r for r in d['registrations']}
        for sku,r in regs.items(): products[sku]={k:x for k,x in r.items() if k!='file'}
        rep.require(p['filename']==d['file'] and p['vendor_id']==d['vendor_id'] and not p['issues'] and p['status']==p['review_status'] and p.get('human_review'),'Invalid page approval')
        skus=[a['product_sku'] for a in p['associations']]
        rep.require(len(skus)==len(set(skus)) and all(s in regs for s in skus),'Invalid association')
        rep.require(all(all(a.get(k)==x for k,x in regs[a['product_sku']].items()) for a in p['associations']),'Association metadata mismatch')
        if p['status']=='EXCLUDED':
            rep.require(not skus,'Excluded page has associations'); excluded.append(dict(document_id=p['document_id'],page=p['page'])); continue
        rep.require(p['status']=='APPROVED' and skus and p['scope'] in ('MODEL','MULTI_MODEL','COLLECTION'),'Invalid approved page')
        if p['scope']=='MODEL': rep.require(len(skus)==1,'Invalid model scope')
        if p['scope'] in ('MODEL','MULTI_MODEL'): covered.update((p['document_id'],s) for s in skus)
        pages.append(dict({k:p[k] for k in ('document_id','filename','vendor_id','page','content_type','scope','associations')},product_skus=skus,evidence_origin='NEW_EXTRACTION'))
    rep.require(covered=={(i,r['product_sku']) for i,d in docs.items() for r in d['registrations']},'Missing model coverage')
    return list(products.values()),pages,excluded


def represent(approved,source,pdf_dir,image_dir,client,model):
    products,pages,excluded=plan(approved,source,pdf_dir)
    image_dir.mkdir(parents=True,exist_ok=False)
    pages,exceptions,duplicates=rep.extract_new(pages,pdf_dir,image_dir,client,model)
    ids=[i for p in pages for i in rep.check_blocks(p)]; rep.require(len(ids)==len(set(ids)),'Duplicate evidence')
    corpus=dict(status='DRAFT',representation_version=4,approved_manifest_sha256=digest(approved),prior_representation_sha256=None,documents=approved['documents'],products=products,pages=pages,excluded_pages=excluded,visual_model=model,prior_visual_model=None,coordinate_system='Unrotated PDF points, top-left origin; visual regions also retain normalized image coordinates')
    report=dict(status='DRAFT',stage='2A',representation_sha256=digest(corpus),pages=len(pages),products=len(products),reused_pages=0,new_pages=len(pages),new_pages_successful=sum(not p['issues'] and bool(p['blocks']) for p in pages),preserved_evidence_blocks=0,new_evidence_blocks=len(ids),excluded_pages=len(excluded),page_product_associations=sum(len(p['product_skus']) for p in pages),existing_page_visual_calls=0,new_page_visual_responses=sum(len(p['visual_audit']) for p in pages),new_duplicates_suppressed=duplicates,block_counts=dict(Counter(b['kind'] for p in pages for b in p['blocks'])),exceptions=exceptions,page_inventory=[dict(document_id=p['document_id'],filename=p['filename'],page=p['page'],product_skus=p['product_skus'],origin=p['evidence_origin'],counts=dict(Counter(b['kind'] for b in p['blocks'])),issues=p['issues']) for p in pages])
    return rep.integrate(corpus,report,approved,pdf_dir,image_dir/'recovery',client,model)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['localize','prepare','approve','represent']); p.add_argument('--manifest',type=Path,required=True); p.add_argument('--pdf-dir',type=Path,required=True); p.add_argument('--run-dir',type=Path,required=True); p.add_argument('--model',default='gpt-4o'); a=p.parse_args(); root=a.run_dir; source=load(a.manifest)
    def get(n): return load(root/(n+'.json'))
    def put(n,x): write(root/(n+'.json'),x)
    outputs={'localize':['localized','localization_report'],'prepare':['reconciled','reconciliation_report','source_review'],'approve':['approved'],'represent':['representation','representation_report']}[a.action]
    if any((root/(n+'.json')).exists() for n in outputs): p.error('Output already exists; use a new run directory or preserve prior outputs')
    if a.action=='localize':
        from openai import OpenAI
        c,r=localization.run(source,a.pdf_dir,OpenAI(),a.model); put('localized',c); put('localization_report',r)
    elif a.action=='prepare':
        c,r=reconciliation.run(source,get('localized'),get('localization_report'),None,None,None,a.pdf_dir); put('reconciled',c); put('reconciliation_report',r); w=approval_v4.prepare(c,r); put('source_review',w)
    elif a.action=='approve': put('approved',approval_v4.approve(get('reconciled'),get('reconciliation_report'),get('source_review'),source,a.pdf_dir))
    else:
        from openai import OpenAI
        c,r=represent(get('approved'),source,a.pdf_dir,root/'images',OpenAI(),a.model); put('representation',c); put('representation_report',r); print('representation_ready:',r['representation_ready']); raise SystemExit(0 if r['representation_ready'] else 2)
    print(a.action,'completed')

if __name__=='__main__': main()
