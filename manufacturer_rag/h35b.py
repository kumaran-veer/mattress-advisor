"""Generalization entry point; reuses H35 extraction unchanged."""
import argparse, json
from pathlib import Path
from .h35 import run, benchmark_summary, prepare, load, load_registry, digest

def main():
    import time
    from . import h32,h33b,h35
    p=argparse.ArgumentParser()
    for k in ('manifest','representation','representation-report','config','input','snapshot','review','taxonomy-decision','output','llm-model'): p.add_argument('--'+k,required=True)
    p.add_argument('--semantic',nargs='+',required=True); p.add_argument('--sku',action='append',required=True); a=p.parse_args()
    if Path(a.output).exists(): raise FileExistsError(a.output)
    manifest=load(a.manifest); base=load_registry(a.config); snapshot=load(a.snapshot)
    if h33b.run(load(a.input),load(a.review),manifest,base,load(a.taxonomy_decision))!=snapshot: raise ValueError('Snapshot does not reproduce')
    rep=load(a.representation); report=load(a.representation_report); corpora=[load(x) for x in a.semantic]
    blocks,links,chunks,app=prepare(manifest,rep,report,corpora)
    registered={p['product_sku'] for p in rep['products']}
    if len(set(a.sku))!=len(a.sku) or not set(a.sku)<=registered: raise ValueError('Invalid or duplicate SKU')
    if any(not any(sku in app.get(i,set()) and c['unit']['claim_type']=='TECHNICAL_SPECIFICATION' and not c['issues'] for i,c in chunks.items()) for sku in a.sku): raise ValueError('Missing technical semantic coverage')
    from openai import OpenAI
    client=OpenAI(); audit=[]
    def ask(prompt,schema):
        start=time.monotonic(); record=dict(raw=None,finish_reason=None,refusal=None,usage=None); audit.append(record)
        try:
            response=client.chat.completions.create(model=a.llm_model,temperature=0,messages=[dict(role='user',content=prompt)],response_format=dict(type='json_schema',json_schema=dict(name='h35_assessment',strict=True,schema=schema)))
            c=response.choices[0]; record.update(raw=c.message.content,finish_reason=c.finish_reason,refusal=c.message.refusal,usage=response.usage.model_dump() if response.usage else None)
            if c.finish_reason!='stop' or c.message.refusal: raise ValueError('Incomplete/refused response')
            return json.loads(c.message.content)
        finally: record['latency_seconds']=time.monotonic()-start
    raw=run(manifest,rep,report,corpora,base,ask,a.sku,snapshot)
    result=h32.run(raw); result.update(stage='2B-H.3.5B',audit=audit,llm_model=a.llm_model,approved_vocabulary_sha256=digest(snapshot)); result['summary']['llm_calls']=len(audit); result['benchmark']=benchmark_summary(result); result['selected_skus']=a.sku; result['experiment_mode']='GENERALIZATION'
    with Path(a.output).open('x') as f: json.dump(result,f,indent=2,ensure_ascii=False)
    print(json.dumps({'summary':result['summary'],'benchmark':result['benchmark']},indent=2))
    if result['summary']['failed_calls']: raise SystemExit(1)
if __name__=='__main__': main()
