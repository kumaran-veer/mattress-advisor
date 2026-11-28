"""Stage 2A V4: preserve frozen evidence, extract only new approved pages."""
import argparse, hashlib, json, copy, re
from pathlib import Path
from collections import Counter
from .approval import load, write, digest
from .visual_representation import segmented_visual, recover_region


def extract_new(pages,pdf_dir,image_dir,client,model):
    import pymupdf as fitz
    result=[]; exceptions=[]; duplicates=0; prior={}; visual='all'
    for p in pages:
        record=dict(p,blocks=[],visual_audit=[],issues=[]); result.append(record)
        def issue(code,detail=''):
            record['issues'].append(code); exceptions.append(dict(document_id=p['document_id'],page=p['page'],issue=code,detail=detail))
        def add(kind,bbox,data,status):
            body=dict(kind=kind,bbox=list(bbox) if bbox is not None else None,data=data,verification_status=status)
            body['evidence_id']=digest([p['document_id'],p['page'],body]); record['blocks'].append(body)
        with fitz.open(pdf_dir/p['filename']) as pdf:
            page=pdf[p['page']-1]; record['page_size_points']=[page.rect.width,page.rect.height]; record['rotation']=page.rotation
            for b in page.get_text('blocks',sort=True):
                if b[6]==0 and b[4].strip(): add('PDF_TEXT_BLOCK',b[:4],{'text':b[4]},'SOURCE_TEXT')
            # Keep word coordinates even when table detection cannot reconstruct a table.
            record['words']=[dict(bbox=list(w[:4]),text=w[4],block=w[5],line=w[6],word=w[7]) for w in page.get_text('words')]
            try:
                for t in page.find_tables().tables:
                    rows=t.extract(); add('PDF_TABLE_CANDIDATE',t.bbox,{'rows':rows,'cells':[list(c) if c else None for c in t.cells]},'PENDING_REVIEW')
            except Exception as e: issue('TABLE_DETECTION_FAILED',str(e))
            pix=page.get_pixmap(matrix=fitz.Matrix(2.5,2.5),alpha=False); png=pix.tobytes('png'); name=f"{p['document_id']}-p{p['page']:03}.png"; (image_dir/name).write_bytes(png)
            record['image']=dict(filename=name,sha256=hashlib.sha256(png).hexdigest(),width=pix.width,height=pix.height)
            if visual=='never': issue('VISUAL_NOT_RUN'); continue
            try:
                old=prior.get((p['document_id'],p['page']))
                v=None
                if old and visual in ('replay','repair'):
                    if old['image']['sha256']!=record['image']['sha256']: raise ValueError('Replay image mismatch')
                    record['visual_audit']=list(old['visual_audit'])
                    if old.get('visual_consolidated') is not None:
                        v=old['visual_consolidated']
                        record['visual_consolidated']=v
                        record['visual_provenance']=old.get('visual_provenance')
                        record['visual_duplicates_suppressed']=old.get('visual_duplicates_suppressed',0)
                    else:
                        for entry in reversed(old['visual_audit']):
                            if entry.get('region_id','page')=='page' and entry['finish_reason']=='stop' and not entry.get('refusal'):
                                v=json.loads(entry['raw']); break
                needs_table=any(b['kind']=='PDF_TABLE_CANDIDATE' for b in record['blocks'])
                if visual=='repair' and v is not None and needs_table and not any(r.get('kind')=='TABLE' for r in v['regions']):
                    v=None
                if v is None:
                    if visual=='replay': raise ValueError('No complete replay response')
                    table_boxes=[]
                    for block in record['blocks']:
                        if block['kind']=='PDF_TABLE_CANDIDATE':
                            t=fitz.Rect(block['bbox'])*page.rotation_matrix
                            table_boxes.append((t.x0*pix.width/page.rect.width,t.y0*pix.height/page.rect.height,t.x1*pix.width/page.rect.width,t.y1*pix.height/page.rect.height))
                    force_split=bool(old and old.get('visual_audit') and old['visual_audit'][-1].get('finish_reason')=='length' and old['visual_audit'][-1].get('region_id','page')=='page')
                    v,provenance,suppressed=segmented_visual(client,model,png,record['visual_audit'],table_boxes,force_split)
                    record.update(visual_consolidated=v,visual_provenance=provenance,visual_duplicates_suppressed=suppressed)
                duplicates+=record.get('visual_duplicates_suppressed',0)
                if not isinstance(v,dict) or set(v)!={'regions','uncertainties'} or not isinstance(v['regions'],list) or not isinstance(v['uncertainties'],list) or not all(isinstance(x,str) for x in v['uncertainties']): raise ValueError('Invalid visual response')
                if not v['regions']: issue('EMPTY_VISUAL_RESPONSE')
                if needs_table and not any(r.get('kind')=='TABLE' for r in v['regions']): issue('VISUAL_TABLE_MISSING')
                for region_index,raw in enumerate(v['regions']):
                    r=recover_region(raw)
                    if r is None: issue('INVALID_VISUAL_CONTENT',repr(raw)); continue
                    b=r['bbox']; rect=None
                    if b is not None:
                        rect=fitz.Rect(b[0]*page.rect.width/1000,b[1]*page.rect.height/1000,b[2]*page.rect.width/1000,b[3]*page.rect.height/1000)*page.derotation_matrix
                    elif raw['bbox'] is not None: issue('INVALID_REGION_COORDINATES',repr(raw['bbox']))
                    rows=r['rows']; normalized=rows
                    if r['kind']=='TABLE':
                        normalized=[row for row in rows if any(c.strip() for c in row)]
                        if len(normalized)>2 and len(normalized[0])==1 and len(normalized[1])>1: normalized=normalized[1:]
                        if not normalized or len({len(row) for row in normalized})!=1: issue('TABLE_STRUCTURE_REVIEW',repr(rows))
                    add('VISUAL_'+r['kind'],rect,{'text':r['text'],'rows':rows,'normalized_rows':normalized,'normalized_image_bbox':b,'raw_image_bbox':raw['bbox'],'location_precision':'REGION' if b is not None else 'PAGE'},'PENDING_REVIEW')
                    if record.get('visual_provenance') is not None:
                        record['blocks'][-1]['visual_sources']=record['visual_provenance'][region_index]
                for u in v['uncertainties']: issue('VISUAL_UNCERTAINTY',u)
            except Exception as e: issue('VISUAL_FAILED',str(e))
        ids=[b['evidence_id'] for b in record['blocks']]
        if len(ids)!=len(set(ids)): duplicates+=len(ids)-len(set(ids)); record['blocks']=list({b['evidence_id']:b for b in record['blocks']}.values())
    return result,exceptions,duplicates

def require(ok,msg):
    if not ok: raise ValueError(msg)

def key(p): return (p['document_id'],p['page'])

def check_blocks(p):
    ids=[]
    for b in p['blocks']:
        body={k:v for k,v in b.items() if k not in ('evidence_id','visual_sources')}
        require(b['evidence_id']==digest([p['document_id'],p['page'],body]),'Evidence hash mismatch: '+str(key(p)))
        ids.append(b['evidence_id'])
    require(len(ids)==len(set(ids)),'Duplicate evidence ID')
    return ids

def prepare(approved,prior,prior_approved):
    require(approved['status']=='APPROVED' and approved['approval_version']==1,'Expected approved V4 corpus')
    require(prior['representation_version']==2 and prior['approved_manifest_sha256']==digest(prior_approved),'Prior representation approval mismatch')
    docs={d['document_id']:d for d in approved['documents']}
    require(len(docs)==len(approved['documents']),'Duplicate document')
    products={}; expected=set()
    for did,d in docs.items():
        require(did==digest([d['vendor_id'],d['sha256']]),'Document identity mismatch')
        require(Path(d['file']).name==d['file'],'Unsafe filename')
        expected.update((did,n) for n in range(1,d['pages']+1))
        for r in d['registrations']:
            sku=r['product_sku']; require(isinstance(sku,str) and bool(sku.strip()),'Invalid SKU')
            product={k:v for k,v in r.items() if k!='file'}
            require(sku not in products or products[sku]==product,'Conflicting product registration')
            products[sku]=product
    require(len(approved['pages'])==len(expected) and {key(p) for p in approved['pages']}==expected,'Physical page accounting mismatch')
    olddocs={d['document_id']:d for d in prior['documents']}; oldmodels={m['model_key']:m for m in prior['models']}
    old={key(p):p for p in prior['pages']}; require(len(old)==len(prior['pages']),'Duplicate prior page')
    reused=[]; new=[]; excluded=[]; coverage=set(); allids=[]
    for p in approved['pages']:
        d=docs[p['document_id']]; require(p['filename']==d['file'] and p['vendor_id']==d['vendor_id'],'Page document mismatch')
        require(not p['issues'] and p['status']==p['review_status'] and p.get('human_review'),'Unresolved approval')
        skus=[a['product_sku'] for a in p['associations']]; regs={r['product_sku']:r for r in d['registrations']}
        require(len(skus)==len(set(skus)) and all(s in regs for s in skus),'Invalid page SKU')
        for a in p['associations']:
            require(all(a.get(k)==v for k,v in regs[a['product_sku']].items()),'Association metadata mismatch')
        if p['status']=='EXCLUDED':
            require(not skus,'Excluded page has associations'); excluded.append(key(p)); continue
        require(p['status']=='APPROVED' and skus,'Invalid page approval')
        if p['scope']=='MODEL':
            require(len(skus)==1,'Model scope mismatch'); coverage.update(skus)
        meta={k:p[k] for k in ('document_id','filename','vendor_id','page','content_type','scope')}
        meta.update(product_skus=skus,associations=copy.deepcopy(p['associations']))
        if key(p) not in old:
            new.append(dict(meta,evidence_origin='NEW_EXTRACTION')); continue
        o=old[key(p)]; od=olddocs[p['document_id']]
        require(od['sha256']==d['sha256'] and od['filename']==d['file'] and o['content_type']==p['content_type'] and not o['issues'],'Prior page incompatible')
        # Match historical model labels to registered identities; numeric Hush labels are explicit heading suffixes.
        mapped=[]
        for mk in o['model_keys']:
            m=oldmodels[mk]; candidates=[]
            for r in d['registrations']:
                if m['vendor_id']!=r['vendor_id'] or (m.get('collection') or '').casefold()!=(r['collection_name'] or '').casefold(): continue
                label=m['model'].casefold(); target=r['model'].casefold()
                if label==target or (target.isdecimal() and label==f"{r['collection_name']} Mattress {target}".casefold()): candidates.append(r['product_sku'])
            require(len(candidates)==1,'Historical model mapping ambiguous: '+mk); mapped+=candidates
        require(set(mapped)==set(skus),'Historical applicability differs from approval')
        allids+=check_blocks(o)
        migrated=copy.deepcopy(o); migrated.pop('model_keys'); migrated.update(meta,evidence_origin='REUSED',prior_model_keys=o['model_keys']); reused.append(migrated)
    require(coverage==set(products),'Incomplete model-specific coverage')
    require({key(p) for p in reused}==set(old),'Prior pages not fully reused')
    require(len(allids)==len(set(allids)),'Duplicate global evidence IDs')
    return products,reused,new,excluded

def migrate(approved,prior,prior_approved,pdf_dir,image_dir,client,model):
    import pymupdf as fitz
    products,reused,new,excluded=prepare(approved,prior,prior_approved)
    for d in approved['documents']:
        path=pdf_dir/d['file']; require(hashlib.sha256(path.read_bytes()).hexdigest()==d['sha256'],'PDF checksum mismatch: '+d['file'])
        with fitz.open(path) as pdf: require(len(pdf)==d['pages'],'PDF page count mismatch')
    image_dir.mkdir(parents=True,exist_ok=False)
    fresh,exceptions,duplicates=extract_new(new,pdf_dir,image_dir,client,model)
    pages=reused+fresh; order={key(p):i for i,p in enumerate(approved['pages'])}; pages.sort(key=lambda p:order[key(p)])
    ids=[i for p in pages for i in check_blocks(p)]; require(len(ids)==len(set(ids)),'Global evidence collision')
    require({key(p) for p in fresh}=={key(p) for p in new},'New page coverage mismatch')
    corpus=dict(status='DRAFT',representation_version=4,approved_manifest_sha256=digest(approved),prior_representation_sha256=digest(prior),documents=approved['documents'],products=list(products.values()),pages=pages,excluded_pages=[dict(document_id=d,page=n) for d,n in excluded],visual_model=model,prior_visual_model=prior['visual_model'],coordinate_system=prior['coordinate_system'])
    report=dict(status='DRAFT',stage='2A',representation_sha256=digest(corpus),pages=len(pages),products=len(products),reused_pages=len(reused),new_pages=len(fresh),new_pages_successful=sum(not p['issues'] and bool(p['blocks']) for p in fresh),preserved_evidence_blocks=sum(len(p['blocks']) for p in reused),new_evidence_blocks=sum(len(p['blocks']) for p in fresh),excluded_pages=len(excluded),page_product_associations=sum(len(p['product_skus']) for p in pages),existing_page_visual_calls=0,new_page_visual_responses=sum(len(p['visual_audit']) for p in fresh),new_duplicates_suppressed=duplicates,block_counts=dict(Counter(b['kind'] for p in pages for b in p['blocks'])),exceptions=exceptions,page_inventory=[dict(document_id=p['document_id'],filename=p['filename'],page=p['page'],product_skus=p['product_skus'],origin=p['evidence_origin'],counts=dict(Counter(b['kind'] for b in p['blocks'])),issues=p['issues']) for p in pages])
    return integrate(corpus,report,approved,pdf_dir,image_dir/'recovery',client,model)

def integrate(corpus,report,approved,pdf_dir,image_dir,client,model):
    # Local import avoids circular dependency with standalone recovery.
    from .representation_quality import assess
    from .representation_recovery import recover
    corpus=copy.deepcopy(corpus); report=copy.deepcopy(report)
    for p in corpus['pages']:
        for f in assess(p):
            if f['recoverable'] and f['issue'] not in p['issues']:
                p['issues'].append(f['issue'])
    report['representation_sha256']=digest(corpus)
    # One bounded recovery invocation; unresolved issues remain visible.
    result,out=recover(corpus,report,approved,pdf_dir,image_dir,client,model)
    out['stage']='2A.4'
    out['representation_ready']=not out['exceptions'] and not any(a['findings'] for a in out['quality_assessments']) and all(p['blocks'] for p in result['pages'])
    return result,out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ('manifest','pdf-dir','image-dir','output','report'): parser.add_argument('--'+n,type=Path,required=True)
    for n in ('prior-representation','prior-approved','resume','resume-report'): parser.add_argument('--'+n,type=Path)
    parser.add_argument('--llm-model',default='gpt-4o'); a=parser.parse_args()
    if any(p.exists() for p in (a.output,a.report,a.image_dir)) or len({p.resolve() for p in (a.output,a.report,a.image_dir)})!=3: parser.error('Use new distinct output paths')
    from openai import OpenAI
    if a.resume:
        if not a.resume_report or a.prior_representation or a.prior_approved: parser.error('Resume requires --resume-report and no migration inputs')
        source,report=load(a.resume),load(a.resume_report)
        require(report['representation_sha256']==digest(source),'Resume report checksum mismatch')
        c,r=integrate(source,report,load(a.manifest),a.pdf_dir,a.image_dir,OpenAI(),a.llm_model)
    else:
        if not a.prior_representation or not a.prior_approved or a.resume_report: parser.error('Migration requires both prior inputs')
        c,r=migrate(load(a.manifest),load(a.prior_representation),load(a.prior_approved),a.pdf_dir,a.image_dir,OpenAI(),a.llm_model)
    write(a.output,c); write(a.report,r); print(json.dumps({k:v for k,v in r.items() if k not in ('page_inventory','exceptions')},indent=2)); print('Exceptions:',len(r['exceptions']))
if __name__=='__main__': main()
