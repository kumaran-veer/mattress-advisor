"""Historical Stage 2A representation CLI."""
"""Stage 2A: source representation only; visual transcription is never verified evidence."""
import argparse, hashlib, json, math, base64
from pathlib import Path
from collections import Counter
from .approval import load, write, digest
from .discovery import obj, arr, STR

from .visual_representation import *
def represent(manifest,draft,review,pdf_dir,image_dir,client=None,model='gpt-4o',visual='all',replay=None):
    import pymupdf as fitz
    from .extraction import plan
    docs,models,pages=plan(manifest,draft,review,pdf_dir)
    if visual not in ('all','never','replay','repair'): raise ValueError('Invalid visual mode')
    image_dir.mkdir(parents=True,exist_ok=False)
    result=[]; exceptions=[]; duplicates=0
    prior={}
    if replay is not None:
        if replay.get('approved_manifest_sha256')!=digest(manifest): raise ValueError('Replay manifest mismatch')
        prior={(p['document_id'],p['page']):p for p in replay['pages']}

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
                needs_table=p['filename'].startswith(('KINGSDOWN','HUSH')) and p['content_type']=='PRODUCT_SPECIFICATION'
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
    corpus=dict(status='DRAFT',representation_version=2,approved_manifest_sha256=digest(manifest),documents=docs,models=models,pages=result,visual_model=model,coordinate_system='Unrotated PDF points, top-left origin; visual regions also retain normalized image coordinates')
    report=dict(status='DRAFT',duplicates_suppressed=duplicates,pages=len(result),models=len(models),block_counts=dict(Counter(b['kind'] for p in result for b in p['blocks'])),exceptions=exceptions,page_inventory=[dict(document_id=p['document_id'],filename=p['filename'],page=p['page'],model_keys=p['model_keys'],counts=dict(Counter(b['kind'] for b in p['blocks'])),issues=p['issues']) for p in result])
    return corpus,report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('manifest','draft','review','pdf-dir','image-dir','output','report'): p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--llm-model',default='gpt-4o'); p.add_argument('--visual',choices=['all','never','replay','repair'],default='all'); p.add_argument('--replay',type=Path); a=p.parse_args()
    if a.output.exists() or a.report.exists() or a.image_dir.exists() or a.output.resolve()==a.report.resolve(): p.error('Use new, distinct output paths and image directory')
    client=None
    if a.visual in ('all','repair'):
        from openai import OpenAI
        client=OpenAI()
    c,r=represent(load(a.manifest),load(a.draft),load(a.review),a.pdf_dir,a.image_dir,client,a.llm_model,a.visual,load(a.replay) if a.replay else None)
    write(a.output,c); write(a.report,r); print(json.dumps({k:v for k,v in r.items() if k not in ('exceptions','page_inventory')},indent=2)); print('Exceptions:',len(r['exceptions']))
if __name__=='__main__': main()
