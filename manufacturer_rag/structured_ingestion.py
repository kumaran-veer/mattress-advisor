"""Fresh structured extraction checkpoint; never publishes knowledge."""
import argparse, json, os
from pathlib import Path
from collections import Counter
from .structured_engine import run, norm, source_text
from .structured_attribute_extraction import prepare
from .attribute_registry import validate
from .vocabulary_approval import digest
from .structured_derivation import derive
from .structured_value_merge import unique

def extract(manifest, rep, report, snapshot, ask, discovery):
    if snapshot['status'] != 'VOCABULARY_APPROVED': raise ValueError('Approved vocabulary required')
    base=[snapshot[k] for k in ('registry','vocabularies','materials')]
    validate(*base)
    blocks,links,_,_=prepare(manifest,rep,report,[discovery])
    skus=sorted({r['product_sku'] for d in manifest['documents'] for r in d['registrations']})
    result=run(manifest,rep,report,[discovery],base,ask,skus,snapshot)
    attrs={a['code']:a for a in base[0]['attributes']}
    rows=result['assessments']; keys=[(r['product_sku'],r['attribute_code']) for r in rows]
    if len(keys)!=len(set(keys)) or set(keys)!={(s,a) for s in skus for a in attrs}: raise ValueError('Incomplete assessment matrix')
    for r in rows:
        if attrs[r['attribute_code']]['assessment']=='derived': continue
        for v in r['values']:
            ev=v['evidence']; valid=bool(ev) and all(e['id'] in blocks and r['product_sku'] in links[e['id']] and norm(e['quote']) and norm(e['quote']) in norm(source_text(blocks[e['id']])) for e in ev)
            model=valid and any(blocks[e['id']]['_scope']=='MODEL' for e in ev)
            v['free_text_policy']='RESTRICTED_PENDING_CLAIM_REVIEW'
            if v['status']=='KNOWN' and not model:
                v.update(prior_normalized_value=v['value'],value=None,status='REVIEW_REQUIRED')
            if v['status']=='KNOWN' and r['attribute_code']=='coil_count' and 'microcoil count' in norm(' '.join(e['quote'] for e in ev)).replace('micro coil','microcoil'):
                v.update(component='MICROCOILS',relationship='UNSPECIFIED')
        known=[v for v in r['values'] if v['status']=='KNOWN']
        conflict=attrs[r['attribute_code']]['cardinality']=='single' and any(x['value']!=y['value'] and (x['size']==y['size'] or None in (x['size'],y['size'])) for x in known for y in known)
        if conflict:
            for v in known: v.update(prior_normalized_value=v['value'],value=None,status='REVIEW_REQUIRED')
        r['status']='KNOWN' if known and not conflict else 'UNKNOWN'
    for sku in skus:
        local=[r for r in rows if r['product_sku']==sku]
        for r in local:
            if attrs[r['attribute_code']]['assessment']!='derived': continue
            r['values']=derive(r['attribute_code'],local,base[2]); r['status']='KNOWN' if r['values'] else 'UNKNOWN'
            for v in r['values']:
                v['dependency_value_ids']=sorted(set(v['dependency_value_ids'])); v['evidence']=unique(v['evidence']); v['value_id']=digest(['derived-value-v1',sku,r['attribute_code'],v['value'],v['dependency_value_ids']])
    result['approved_vocabulary_sha256']=digest(snapshot)
    result['summary'].update(statuses=dict(Counter(r['status'] for r in rows)),value_statuses=dict(Counter(v['status'] for r in rows for v in r['values'])))
    result['status']='EXTRACTION_FAILED' if result['summary']['failed_calls'] else 'DRAFT_PENDING_REVIEW'
    return result

def check_discovery(manifest,rep,report,discovery,dr):
    prepare(manifest,rep,report,[discovery])
    if dr.get('knowledge_sha256')!=digest(discovery): raise ValueError('Discovery report identity mismatch')
    if discovery.get('experiment_scope')!='FULL' or dr['pages_planned']!=len(rep['pages']) or dr['pages_successful']!=len(rep['pages']) or dr['pages_with_chunks']!=len(rep['pages']): raise ValueError('Incomplete specification discovery; inspect report')
    if any(e.get('issue') in ('EXTRACTION_FAILED','EMPTY_EXTRACTION') for e in dr['exceptions']): raise ValueError('Failed specification discovery')
    if {(c['document_id'],c['page']) for c in discovery['chunks']}!={(p['document_id'],p['page']) for p in rep['pages']}: raise ValueError('Discovery page inventory mismatch')

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--run-dir',required=True,type=Path); p.add_argument('--snapshot',required=True,type=Path); p.add_argument('--llm-model',default='gpt-4o'); a=p.parse_args()
    load=lambda p:json.loads(p.read_text()); out=a.run_dir/'structured_extraction_revised.json'
    if out.exists(): raise FileExistsError(out)
    from openai import OpenAI
    client=OpenAI(); audit=[]
    from .semantic_extraction_v4 import extract as discover
    from .semantic_extraction_v4 import prepare as validate_source
    manifest,rep,report=(load(a.run_dir/n) for n in ('approved.json','representation.json','representation_report.json'))
    snapshot=load(a.snapshot)
    validate_source(manifest,rep,report)
    validate(*(snapshot[k] for k in ('registry','vocabularies','materials')))
    if snapshot['status']!='VOCABULARY_APPROVED': raise ValueError('Approved vocabulary required')
    dp=a.run_dir/'specification_discovery.json'; rp=a.run_dir/'specification_discovery_report.json'
    if dp.exists() or rp.exists():
        discovery,dr=load(dp),load(rp)
    else:
        discovery,dr=discover(manifest,rep,report,client,a.llm_model)
        dr['knowledge_sha256']=digest(discovery)
        for path,data in ((dp,discovery),(rp,dr)):
            with path.open('x') as f: json.dump(data,f,ensure_ascii=False,indent=2)
    check_discovery(manifest,rep,report,discovery,dr)
    def ask(prompt,schema):
        rec={}; audit.append(rec)
        response=client.chat.completions.create(model=a.llm_model,temperature=0,messages=[{'role':'user','content':prompt}],response_format={'type':'json_schema','json_schema':{'name':'structured_assessment','strict':True,'schema':schema}})
        c=response.choices[0]; rec.update(raw=c.message.content,finish_reason=c.finish_reason,refusal=c.message.refusal)
        if c.finish_reason!='stop' or c.message.refusal: raise ValueError('Incomplete or refused extraction')
        return json.loads(c.message.content)
    result=extract(manifest,rep,report,snapshot,ask,discovery); result['discovery_summary']={k:dr[k] for k in ('pages_planned','pages_successful','chunks','claim_counts')}; result['audit']=audit; result['llm_model']=a.llm_model
    with out.open('x') as f: json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result['summary'],indent=2))
    if result['status']=='EXTRACTION_FAILED': raise SystemExit(1)
if __name__=='__main__': main()
