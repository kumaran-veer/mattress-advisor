import argparse, hashlib, json, os, math
from pathlib import Path
from collections import Counter

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

NAMES={'semantic':'manufacturer_knowledge_approved_v1.json','structured':'structured_attributes_approved_v1.json','approval':'manufacturer_knowledge_decisions_v1.json','report':'manufacturer_approval_report_v1.json','manifest':'approved_corpus_v4.json','representation':'document_representation_v4_integrated_b.json','vocabulary':'approved_vocabulary_snapshot_h36b.json'}
MODEL='text-embedding-3-small'

def prepare(paths):
    d={k:json.loads(Path(p).read_text()) for k,p in paths.items()}; s,t,r,m,b,v=(d[k] for k in ('semantic','structured','report','manifest','representation','vocabulary'))
    for k in ('semantic','structured','approval'):
        if digest(d[k])!=r[k+'_sha256']: raise ValueError('Digest mismatch: '+k)
    for k in ('manifest','representation'):
        if digest(d[k])!=s['input_sha256'][k]: raise ValueError('Digest mismatch: '+k)
    if digest(v)!=t['approved_vocabulary_sha256']: raise ValueError('Vocabulary digest mismatch')
    rows={}; add=lambda table,*row: rows.setdefault(table,[]).append(row)
    for vendor in sorted({p['vendor_id'] for p in b['products']}): add('manufacturer',vendor)
    for vendor,col in sorted({(p['vendor_id'],p['collection_name']) for p in b['products'] if p['collection_name']}): add('manufacturer_collection',vendor,col)
    for p in b['products']: add('manufacturer_product',p['product_sku'],p['vendor_id'],p['collection_name'],p['model'])
    defs={a['code']:a for a in v['registry']['attributes']}
    for k,a in defs.items(): add('attribute_definition',k,a)
    voc=dict(v['vocabularies']['vocabularies']); voc['materials']=v['materials']['materials']
    for domain,entries in voc.items():
        for e in entries:
            add('vocabulary_value',domain,e['code'],e)
            for alias in e.get('aliases',[]): add('vocabulary_alias',domain,e['code'],alias,'','')
    for a in v['scoped_aliases']:
        domain=defs[a['attribute']]['vocabulary']
        add('vocabulary_alias',domain,a['code'],a['alias'],a['attribute'],a['vendor'] or '')
    for doc in m['documents']: add('source_document',doc['document_id'],'MANUFACTURER',doc['file'],doc)
    for p in b['pages']:
        for e in p['blocks']: add('source_evidence',e['evidence_id'],p['document_id'],p['page'],e)
    evidence={x[0] for x in rows['source_evidence']}; values={x['value_id']:x for a in t['assessments'] for x in a['values']}
    for a in t['assessments']:
        sku,code=a['product_sku'],a['attribute_code']; add('attribute_assessment',sku,code,a['status'],a['approval_status'],{k:x for k,x in a.items() if k!='values'})
        for x in a['values']:
            approved=x['approval_status']=='APPROVED'; val=x.get('value') if approved else None; unit=None
            if isinstance(val,dict): unit=val['unit']; val=val['amount']
            elif code=='coil_count' and approved: unit='count'
            if approved and (x['status']!='KNOWN' or not isinstance(val,(str,int,float,bool))): raise ValueError('Invalid approved value')
            if approved and any(values[z]['approval_status']!='APPROVED' for z in x.get('dependency_value_ids',[])): raise ValueError('Restricted dependency')
            add('attribute_value',x['value_id'],sku,code,x['status'],x['approval_status'],val if isinstance(val,str) else None,val if type(val) in (int,float) else None,val if type(val)==bool else None,unit,x.get('size'),x.get('applicability','MODEL_WIDE'),x.get('component'),x.get('relationship'),x.get('material_role'),x.get('material_subtype'),x)
            for e in x.get('evidence',[]): add('attribute_value_evidence',x['value_id'],e['id'],e['quote'])
            for dep in x.get('dependency_value_ids',[]): add('attribute_value_dependency',x['value_id'],dep)
    texts={}; chunks={c['chunk_id']:c for c in s['chunks']}
    for c in s['chunks']:
        cid=c['chunk_id']; approved=c['approval_status']=='APPROVED'; content=c['retrieval_content']; text=None
        if approved:
            if c['restricted'] or content!=c['source_content']: raise ValueError('Invalid approved chunk')
            text=content if isinstance(content,str) else json.dumps(content,ensure_ascii=False,sort_keys=True)
            texts[cid]=text
        elif not c['restricted'] or content is not None: raise ValueError('Restricted chunk exposure')
        add('knowledge_chunk',cid,c['document_id'],c['page'],c['section_type'],c['content_format'],c['source_content'],text,c['approval_status'],c['restricted'],c)
        ids={c['primary_evidence_id']} | {e['evidence_id'] for k in ('source_parts','context_evidence') for e in c.get(k,[])}
        for eid in sorted(ids): add('chunk_evidence',cid,eid)
    for a in s['applicability']:
        if a['approval_status']=='APPROVED' and (a['restricted'] or a['chunk_id'] not in texts): raise ValueError('Invalid association')
        add('chunk_product',a['chunk_id'],a['product_sku'],a['applicability_scope'],a['approval_status'],a['restricted'])
    for table,index in [('chunk_evidence',1),('attribute_value_evidence',1)]:
        if any(x[index] not in evidence for x in rows[table]): raise ValueError('Missing evidence')
    counts={'approved_chunks':len(texts),'held_chunks':sum(c['approval_status']=='PENDING_REVIEW' for c in chunks.values()),'metadata_chunks':sum(c['approval_status']=='EXCLUDED' for c in chunks.values()),'approved_associations':sum(x[3]=='APPROVED' for x in rows['chunk_product']),'approved_values':sum(x[4]=='APPROVED' for x in rows['attribute_value']),'restricted_values':sum(x[4]!='APPROVED' for x in rows['attribute_value'])}
    if any(r[k]!=n for k,n in counts.items()): raise ValueError('Report count mismatch')
    return rows,texts,{k:digest(x) for k,x in d.items()},counts

# Zero-based JSONB column positions, matching knowledge_schema.sql.
JSONB_COLUMNS = {
    'attribute_definition': (1,), 'vocabulary_value': (2,),
    'source_document': (3,), 'source_evidence': (3,),
    'attribute_assessment': (4,), 'attribute_value': (15,),
    'knowledge_chunk': (5, 9),
}

def adapt_row(table, row, jsonb):
    positions = JSONB_COLUMNS.get(table, ())
    return tuple(jsonb(x) if i in positions else x for i, x in enumerate(row))

def main():
    p=argparse.ArgumentParser(); p.add_argument('--manifest-dir',type=Path,default=Path('manifests')); p.add_argument('--report',type=Path,default=Path(NAMES['report'])); p.add_argument('--dry-run',action='store_true'); p.add_argument('--release-id',default='manufacturer-v1'); args=p.parse_args()
    paths={k:args.manifest_dir/f for k,f in NAMES.items()}; paths['report']=args.report
    rows,texts,hashes,counts=prepare(paths); print(json.dumps({'counts':counts,'tables':{k:len(v) for k,v in rows.items()}},indent=2))
    if args.dry_run:return
    publish(rows,texts,hashes,counts,args.release_id)

def publish(rows,texts,hashes,counts,release_id):
    import psycopg
    from psycopg.types.json import Jsonb
    from openai import OpenAI
    dsn=os.environ['KNOWLEDGE_DATABASE_URL']
    with psycopg.connect(dsn) as conn:
        conn.execute(Path(__file__).with_name('knowledge_schema.sql').read_text())
        conn.execute("SELECT pg_advisory_xact_lock(31032026)")
        existing=conn.execute('SELECT release_id,digests FROM knowledge.knowledge_release').fetchall()
        if existing:
            if existing==[(release_id,hashes)]:
                n=conn.execute("SELECT count(DISTINCT chunk_id) FROM knowledge.runtime_chunks WHERE domain='MANUFACTURER' AND embedding_model=%s",(MODEL,)).fetchone()[0]
                if n!=len(texts): raise ValueError('Existing release incomplete')
                print('Release already loaded; no embedding calls');return
            raise ValueError('Different release exists; migration required')
        # Initial publication only; reject existing manufacturer data instead of overwriting.
        if conn.execute('SELECT count(*) FROM knowledge.manufacturer_product').fetchone()[0]: raise ValueError('Existing manufacturer data without release')
        # Dependency rows must follow all values.
        order=['manufacturer','manufacturer_collection','manufacturer_product','attribute_definition','vocabulary_value','vocabulary_alias','source_document','source_evidence','attribute_assessment','attribute_value','attribute_value_evidence','attribute_value_dependency','knowledge_chunk','chunk_product','chunk_evidence']
        for table in order:
            for row in rows.get(table,[]):
                vals=adapt_row(table,row,Jsonb)
                conn.execute(f'INSERT INTO knowledge.{table} VALUES ({",".join(["%s"]*len(vals))})'+(' ON CONFLICT DO NOTHING' if table in ('vocabulary_alias','attribute_value_evidence','chunk_evidence') else ''),vals)
        client=OpenAI(); embeddings=[]; ids=list(texts)
        for start in range(0,len(ids),32):
            batch=ids[start:start+32]; response=client.embeddings.create(model=MODEL,input=[texts[i] for i in batch],dimensions=1536)
            if sorted(x.index for x in response.data)!=list(range(len(batch))): raise ValueError('Incomplete embedding batch')
            for x in response.data:
                cid=batch[x.index]; vec=x.embedding
                if len(vec)!=1536 or not all(math.isfinite(y) for y in vec) or not any(vec): raise ValueError('Invalid vector')
                embeddings.append((cid,MODEL,json.dumps(vec),hashlib.sha256(texts[cid].encode()).hexdigest()))
        for row in embeddings: conn.execute('INSERT INTO knowledge.chunk_embedding VALUES (%s,%s,%s::vector,%s)',row)
        for view,expected in [('runtime_attributes',counts['approved_values']),('runtime_assessments',len(rows['attribute_assessment'])),('runtime_chunks',counts['approved_associations'])]:
            n=conn.execute(f'SELECT count(*) FROM knowledge.{view}').fetchone()[0]
            if n!=expected: raise ValueError(f'{view}: {n} != {expected}')
        conn.execute('INSERT INTO knowledge.knowledge_release(release_id,digests) VALUES (%s,%s)',(release_id,Jsonb(hashes)))
    print(f"Committed {release_id}: {len(texts)} embeddings, {counts['approved_associations']} authorized associations")

if __name__=='__main__': main()
