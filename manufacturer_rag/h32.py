"""Offline reconciliation of draft structured material facts, not physical layer inventory."""
import argparse, copy, json, hashlib, re, unicodedata
from collections import Counter
from pathlib import Path
from .h21_derivation import derive
MATERIALS={'comfort_layer_materials','support_core_materials','cover_quilting_materials'}
DERIVED={'contains_latex','contains_memory_foam','contains_natural_materials','certified_organic_materials'}
def norm(s):
    return ' '.join(unicodedata.normalize('NFKC',s or '').casefold().split())
def unique(xs):
    return list({json.dumps(x,sort_keys=True,ensure_ascii=False):x for x in xs}.values())
def key(v):
    return (v['value'],v.get('material_role'),v.get('material_subtype'),v.get('applicability'),v.get('size'),v.get('relationship'))
def ids(v): return {e['id'] for e in v['evidence']}
def equivalent(a,b):
    if key(a)!=key(b): return False
    # Do not collapse separate same-phase occurrences merely by name.
    if ids(a)&ids(b): return True
    return a['phase']!=b['phase'] and norm(a['source_description'])==norm(b['source_description']) and bool(norm(a['source_description']))
def merge(a,b):
    a.setdefault('reconciled_candidates',[]).append(copy.deepcopy(b))
    a['evidence']=unique(a['evidence']+b['evidence'])
    a['chunk_ids']=unique(a.get('chunk_ids',[])+b.get('chunk_ids',[]))
    a['source_components']=unique(a.get('source_components',[a.get('source_component','')])+[b.get('source_component','')])
def run(source):
    if source.get('stage')!='2B-H.3.1' or source.get('status')!='DRAFT': raise ValueError('Expected H.3.1 draft')
    x=copy.deepcopy(source); rows=x['assessments']; events=[]
    if len({(r['product_sku'],r['attribute_code']) for r in rows})!=len(rows): raise ValueError('Duplicate assessment')
    for r in rows:
        if r['approval_status']!='PENDING_REVIEW': raise ValueError('Expected pending review')
        if r['attribute_code'] not in MATERIALS: continue
        out=[]
        for v in r['values']:
            matches=[a for a in out if a['status']==v['status']=='KNOWN' and equivalent(a,v)]
            if len(matches)==1:
                a=matches[0]; merge(a,v); events.append({'action':'MERGE','sku':r['product_sku'],'attribute':r['attribute_code'],'retained':a['value_id'],'removed':v['value_id']})
            else: out.append(v)
        r['values']=out
    # Evidence-backed, narrow cross-collection rules. Never infer from 'support' alone.
    for sku in sorted({r['product_sku'] for r in rows}):
        rs={r['attribute_code']:r for r in rows if r['product_sku']==sku}
        for src,dst,pattern in [('comfort_layer_materials','cover_quilting_materials',r'quilting foam'),('support_core_materials','comfort_layer_materials',r'serta®? support gel foam')]:
            a,b=rs[src],rs[dst]; keep=[]
            for v in a['values']:
                matches=[w for w in b['values'] if v['status']==w['status']=='KNOWN' and key(v)==key(w) and ids(v)&ids(w) and any(re.search(pattern,norm(e['quote'])) for e in v['evidence']) and norm(v['source_description'])==norm(w['source_description'])]
                # Serta rule requires separately documented foam core.
                if src=='support_core_materials' and not any('foam core' in norm(e['quote']) for w in a['values'] for e in w['evidence']): matches=[]
                if len(matches)==1:
                    w=matches[0]; merge(w,v); events.append({'action':'RECONCILE_SCOPE','sku':sku,'attribute':src,'destination':dst,'retained':w['value_id'],'removed':v['value_id']})
                else: keep.append(v)
            a['values']=keep
        for r in rs.values():
            if r['attribute_code'] in MATERIALS:
                r['status']='KNOWN' if any(v['status']=='KNOWN' for v in r['values']) else 'UNKNOWN'
                if r['status']=='UNKNOWN': r['reason']='No accepted material after reconciliation'
        for code in DERIVED:
            r=rs[code]; r['values']=derive(code,list(rs.values()),x['proposed_material_taxonomy']); r['status']='KNOWN' if r['values'] else 'UNKNOWN'
            for v in r['values']: v['evidence']=unique(v['evidence'])
    x['stage']='2B-H.3.2'; x['reconciliation_source_sha256']=hashlib.sha256(json.dumps(source,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    x['reconciliation']={'events':events,'counts':dict(Counter(e['action'] for e in events)),'new_llm_calls':0,'policy':'Conservative structured fact consolidation; no physical layer count inference'}
    x['summary']['statuses']=dict(Counter(r['status'] for r in rows)); x['summary']['llm_calls']=0; x['summary']['replayed_calls']=0
    x['prior_benchmark']=x.pop('benchmark',None)
    return x
def main():
    p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    x=run(json.loads(Path(a.input).read_text()));
    with open(a.output,'x') as f: json.dump(x,f,ensure_ascii=False,indent=2)
    print(json.dumps({'summary':x['summary'],'reconciliation':x['reconciliation']['counts']},indent=2))
if __name__=='__main__': main()
