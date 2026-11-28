"""Corpus publication readiness; no publication or model calls."""
import argparse, json, hashlib
from pathlib import Path
from collections import Counter, defaultdict
NAMES=['manifest','representation','corpus','exceptions','structured','segmentation-report']
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)
def unique(items,key):
    out={key(x):x for x in items};require(len(out)==len(items),'Duplicate identifier');return out
def run(m,r,c,e,h,s):
    inputs=dict(zip(NAMES,map(digest,(m,r,c,e,h,s))))
    require(m.get('status')=='APPROVED' and r.get('approved_manifest_sha256')==digest(m),'Manifest lineage mismatch')
    require(s.get('result_sha256')==digest(c),'Segmentation lineage mismatch')
    pk=lambda x:(x['document_id'],x['page'])
    pages=unique([p for p in m['pages'] if p['status']=='APPROVED'],pk)
    rp=unique(r['pages'],pk);require(pages.keys()==rp.keys(),'Page inventory mismatch')
    blocks=unique([dict(b,page_key=pk(p)) for p in r['pages'] for b in p['blocks']],lambda b:b['evidence_id'])
    chunks=unique(c['chunks'],lambda x:x['chunk_id']);ledger=unique(c['evidence_ledger'],lambda x:x['evidence_id'])
    require(blocks.keys()==ledger.keys(),'Ledger coverage mismatch')
    ex=unique(e['exceptions'],lambda x:x['evidence_id']);require(set(ex)=={k for k,v in ledger.items() if 'REVIEW' in v['disposition']},'Exception inventory mismatch')
    for k,x in ex.items():
        require(all(x[a]==v for a,v in ledger[k].items()) and x['source_data']==blocks[k]['data'] and not x['chunk_ids'],'Exception mismatch')
    associations=[];out=[];groups=defaultdict(list);refs=defaultdict(set)
    for cid,x in chunks.items():
        page=pages[pk(x)]; allowed={a['product_sku'] for a in page['associations']};skus=x['candidate_product_skus']
        require(bool(skus) and len(set(skus))==len(skus) and set(skus)<=allowed and x['filename']==page['filename'] and x['applicability_scope']==page['scope'],'Applicability mismatch '+cid)
        require(x['restricted'] is True and x['retrieval_content'] is None and x['approval_status']=='PENDING_REVIEW','Unsafe input')
        def block(eid):
            b=blocks[eid];require(b['page_key']==pk(x),'Cross-page evidence');refs[eid].add(cid);return b['data']
        def span(part):
            t=block(part['evidence_id'])['text'];a,b=part['span'];require(type(a)==type(b)==int and 0<=a<b<=len(t),'Invalid span');return t[a:b]
        d=block(x['primary_evidence_id'])
        if x['content_format']=='TEXT':original=x.get('assembly_separator','').join(span(p) for p in (x.get('source_parts') or [{'evidence_id':x['primary_evidence_id'],'span':x['source_span']}]))
        else:
            require(x['content_format']=='TABLE','Unknown format');original={'text':d.get('text',''),'rows':d['rows']}
        require(original==x['source_content'],'Source mismatch '+cid)
        for p in x.get('context_evidence',[]):require(span(p).strip()==p['heading'].strip(),'Context mismatch')
        metadata=isinstance(original,str) and ' '.join(original.split()) in ('KLUFT','SleepCountry','Silent Partner XTECH EXCLUSIVE TO SleepCountry','KINGS DOWN Silent Partner XTECH EXCLUSIVE TO SleepCountry') and x['section_type']=='OTHER'
        disposition='METADATA_ONLY' if metadata else 'RETRIEVAL_CANDIDATE'
        out.append(dict(x,publication_disposition=disposition))
        for sku in skus:
            associations.append(dict(chunk_id=cid,product_sku=sku,applicability_scope=x['applicability_scope'],approval_status='PENDING_REVIEW',publication_disposition=disposition))
        if not metadata:groups[(page['vendor_id'],tuple(sorted(skus)))].append(cid)
    for eid,l in ledger.items():
        require(pk(l)==blocks[eid]['page_key'] and set(l['chunk_ids'])==refs[eid],'Ledger linkage mismatch')
    products={a['product_sku'] for p in pages.values() for a in p['associations']}
    require({a['product_sku'] for a in h['assessments']}==products,'Structured SKU mismatch')
    draft=dict(stage='2C.4',status='DRAFT',input_sha256=inputs,chunks=out,applicability=associations,unresolved_evidence=list(ex.values()),llm_calls=0)
    worksheet=dict(stage='2D',status='PENDING_REVIEW',draft_sha256=digest(draft),groups=[dict(vendor=v,product_skus=list(skus),chunk_ids=ids,decision='PENDING_REVIEW',excluded_chunk_ids=[],review_notes='') for (v,skus),ids in sorted(groups.items())],structured_dataset_sha256=digest(h),structured_approval='PENDING_REVIEW',policy='Approval authorizes evidence retrieval, not endorsement of manufacturer claims. Review material conflicts and product scope before approval.')
    report=dict(stage='2C.4',status='REVIEW_REQUIRED',draft_sha256=digest(draft),worksheet_sha256=digest(worksheet),chunks=len(out),products=len(products),evidence_blocks=len(blocks),associations=len(associations),candidate_associations=sum(a['publication_disposition']=='RETRIEVAL_CANDIDATE' for a in associations),dispositions=dict(Counter(x['publication_disposition'] for x in out)),exceptions=len(ex),approval_groups=len(groups),llm_calls=0)
    return draft,report,worksheet

def main():
    p=argparse.ArgumentParser()
    for k in NAMES+['output','report','worksheet']:p.add_argument('--'+k,required=True)
    a=p.parse_args();paths=[Path(getattr(a,k)) for k in ['output','report','worksheet']];require(len(set(x.resolve() for x in paths))==3 and not any(x.exists() for x in paths),'Output collision')
    vals=run(*(json.loads(Path(getattr(a,k.replace('-','_'))).read_text()) for k in NAMES))
    for path,val in zip(paths,vals):
        with path.open('x') as f:json.dump(val,f,ensure_ascii=False,indent=2)
    print(json.dumps(vals[1],indent=2))
if __name__=='__main__':main()
