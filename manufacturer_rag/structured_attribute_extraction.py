"""H.2 bounded draft experiment. No publishing or source mutation."""
import argparse,json
from pathlib import Path
from collections import Counter
from .attribute_registry import load_registry
from .vocabulary_approval import digest
from .attribute_projection import project
from .attribute_derivation import derive
from .targeted_attribute_extraction import request
BENCHMARK=['02540M','52541M','52540M','62691M','62692M']
def load(p): return json.loads(Path(p).read_text())
def prepare(manifest,rep,report,corpora):
    if manifest['status']!='APPROVED' or rep['approved_manifest_sha256']!=digest(manifest) or report['representation_sha256']!=digest(rep) or not report['representation_ready'] or report['exceptions']: raise ValueError('Source lineage/readiness mismatch')
    pages={(p['document_id'],p['page']):p for p in rep['pages']}; approved={(p['document_id'],p['page']):p for p in manifest['pages'] if p['status']=='APPROVED'}
    if set(pages)!=set(approved): raise ValueError('Page inventory mismatch')
    blocks={}; links={}; chunks={}; applicability={}
    for k,p in pages.items():
        if p['associations']!=approved[k]['associations'] or set(p['product_skus'])!={a['product_sku'] for a in approved[k]['associations']}: raise ValueError('Applicability mismatch')
        for b in p['blocks']:
            i=b['evidence_id']; body={k:v for k,v in b.items() if k not in ('evidence_id','visual_sources')}
            if i in blocks or i!=digest([*k,body]): raise ValueError('Evidence identity mismatch')
            blocks[i]={**b,'_page':p['page'],'_scope':p['scope'],'_document':p['document_id']}; links[i]=set(p['product_skus'])
    for corpus in corpora:
        if corpus['representation_sha256']!=digest(rep) or corpus['approved_manifest_sha256']!=digest(manifest) or corpus['representation_report_sha256']!=digest(report): raise ValueError('Semantic lineage mismatch')
        for c in corpus['chunks']:
            i=c['chunk_id']; refs=c['unit']['evidence_ids']
            if i in chunks or not refs or any(e not in blocks or (blocks[e]['_document'],blocks[e]['_page'])!=(c['document_id'],c['page']) for e in refs): raise ValueError('Chunk identity/evidence mismatch')
            chunks[i]=c
        for a in corpus['applicability']:
            i=a['chunk_id']; sku=a['product_sku']
            if i not in chunks or any(sku not in links[e] for e in chunks[i]['unit']['evidence_ids']): raise ValueError('Chunk applicability mismatch')
            applicability.setdefault(i,set()).add(sku)
    return blocks,links,chunks,applicability

def run(manifest,rep,report,corpora,registry,ask,skus=BENCHMARK):
    r,v,m=registry; blocks,links,chunks,app=prepare(manifest,rep,report,corpora); products={p['product_sku']:p for p in rep['products']}; direct=[a for a in r['attributes'] if a['assessment']=='direct']; assessments=[]; issues=[]; proposals=[]; calls=[]
    for sku in skus:
        p=products[sku]; bs={i:b for i,b in blocks.items() if sku in links[i]}; cs={i:c for i,c in chunks.items() if sku in app.get(i,set()) and c['unit']['claim_type']=='TECHNICAL_SPECIFICATION' and not c['issues']}; pb={i:bs[i] for c in cs.values() for i in c['unit']['evidence_ids']}; rows={a['code']:{'product_sku':sku,'attribute_code':a['code'],'values':[],'status':'UNKNOWN','approval_status':'PENDING_REVIEW','reason':'No accepted candidate'} for a in direct}
        for phase in ('PROJECTION','TARGETED'):
            attrs=direct if phase=='PROJECTION' else [a for a in direct if rows[a['code']]['status']!='KNOWN' or a['cardinality']=='multiple']
            if not attrs or (phase=='PROJECTION' and not cs): continue
            # Small attribute batches; targeted multi-valued collections may be partial.
            for start in range(0,len(attrs),4):
                batch=attrs[start:start+4]; lookup={a['code']:a for a in batch}; call={'sku':sku,'phase':phase,'attributes':list(lookup)}; calls.append(call)
                try:
                    result=request(ask,p,batch,pb if phase=='PROJECTION' else bs,cs if phase=='PROJECTION' else {},phase)['assessments']; codes=[x['attribute_code'] for x in result]
                    if len(codes)!=len(lookup) or set(codes)!=set(lookup): raise ValueError('Incomplete assessment batch')
                    call['status']='OK'
                except Exception as e:
                    call.update(status='FAILED',error=str(e)); continue
                for item in result:
                    code=item['attribute_code']; row=rows[code]; a=lookup[code]; row['reason']=item['reason']
                    for c in item['candidates']:
                        try: value=project(a,c,pb if phase=='PROJECTION' else bs,cs,v,m,phase)
                        except (ValueError,KeyError,TypeError) as e:
                            issues.append({'sku':sku,'attribute_code':code,'error':str(e),'candidate':c}); continue
                        value['value_id']=digest([sku,value['value_id']]); signature=lambda x:digest([x['raw_value'],x['value'],x['size'],x['component'],x['relationship'],x['qualification']])
                        if any(signature(x)==signature(value) for x in row['values']): continue
                        row['values'].append(value)
                        if value['status']=='PENDING_VOCABULARY_APPROVAL':
                            proposals.append({'request_id':digest([sku,code,value['value_id']]),'base_sha256':digest([r,v,m]),'attribute_code':code,'original_value':value['original_value'],'product_sku':sku,'evidence_ids':[e['id'] for e in value['evidence']],'reason':'Unrecognized source terminology','candidate':value})
                    known=[x for x in row['values'] if x['status']=='KNOWN']; conflict=False
                    if a['cardinality']=='single':
                        for x in known:
                            for y in known:
                                if x['component']==y['component'] and (x['size']==y['size'] or 'MODEL_WIDE' in (x['size'],y['size'])) and x['value']!=y['value']: conflict=True
                    row['status']='UNKNOWN' if conflict or not known else 'KNOWN'; row['collection_completeness']='UNKNOWN' if a['cardinality']=='multiple' else None
                    if conflict: row['reason']='Conflicting candidates; review required'; issues.append({'sku':sku,'attribute_code':code,'error':'Conflicting single values'})
        local=list(rows.values()); assessments.extend(local)
        for a in r['attributes']:
            if a['assessment']!='derived': continue
            values=derive(a['code'],local,m); assessments.append({'product_sku':sku,'attribute_code':a['code'],'values':values,'status':'KNOWN' if values else 'UNKNOWN','approval_status':'PENDING_REVIEW','reason':'Draft positive dependency evidence' if values else 'Insufficient verified scope'})
    return {'status':'DRAFT','stage':'2B-H.2','source_sha256':{'manifest':digest(manifest),'representation':digest(rep),'report':digest(report),'semantic':[digest(c) for c in corpora],'registry':digest([r,v,m])},'assessments':assessments,'vocabulary_requests':proposals,'issues':issues,'calls':calls,'summary':{'products':len(skus),'assessments':len(assessments),'source_chunks':len(chunks),'statuses':dict(Counter(a['status'] for a in assessments)),'failed_calls':sum(c['status']=='FAILED' for c in calls)}}

def main():
    ap=argparse.ArgumentParser();
    for k in ('manifest','representation','representation-report','config','output','llm-model'): ap.add_argument('--'+k,required=True)
    ap.add_argument('--semantic',nargs='+',required=True); ap.add_argument('--sku',action='append',choices=BENCHMARK); args=ap.parse_args()
    if Path(args.output).exists(): raise FileExistsError(args.output)
    from openai import OpenAI
    client=OpenAI(); audit=[]
    def ask(prompt,schema):
        response=client.chat.completions.create(model=args.llm_model,temperature=0,messages=[{'role':'user','content':prompt}],response_format={'type':'json_schema','json_schema':{'name':'attribute_assessment','strict':True,'schema':schema}})
        c=response.choices[0]; audit.append({'usage':response.usage.model_dump() if response.usage else None,'finish_reason':c.finish_reason,'raw':c.message.content,'refusal':c.message.refusal})
        if c.finish_reason!='stop' or c.message.refusal: raise ValueError('Incomplete/refused response')
        return json.loads(c.message.content)
    result=run(load(args.manifest),load(args.representation),load(args.representation_report),[load(p) for p in args.semantic],load_registry(args.config),ask,args.sku or BENCHMARK); result['audit']=audit
    with Path(args.output).open('x') as f: json.dump(result,f,indent=2,ensure_ascii=False)
    print(json.dumps(result['summary'],indent=2)); print('Vocabulary requests:',len(result['vocabulary_requests']),'Issues:',len(result['issues']))
if __name__=='__main__': main()
