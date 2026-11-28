"""Shared structured value reconciliation helpers."""
import copy, json, unicodedata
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
