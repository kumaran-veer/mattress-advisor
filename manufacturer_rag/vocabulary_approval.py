"""Apply explicit reviewer decisions to a new vocabulary snapshot, never in place."""
import copy, hashlib, json
from pathlib import Path
try:
    from .attribute_registry import load_registry, validate, index, key
except ImportError:
    from attribute_registry import load_registry, validate, index, key

def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def apply(r,v,m,decisions):
    v,m=copy.deepcopy(v),copy.deepcopy(m)
    base=digest([r,v,m]); seen=set(); audit=[]
    for d in decisions:
        if d['base_sha256']!=base or d['request_id'] in seen: raise ValueError('Stale or duplicate decision')
        seen.add(d['request_id'])
        for field in ('request_id','reviewer','original_value','product_sku','reason'):
            if not isinstance(d[field],str) or not d[field].strip(): raise ValueError('Missing '+field)
        if not d['evidence_ids'] or any(not isinstance(e,str) or not e.strip() for e in d['evidence_ids']): raise ValueError('Evidence required')
        a=next(a for a in r['attributes'] if a['code']==d['attribute_code']); vocab=a['vocabulary']
        if not vocab: raise ValueError('Attribute has no controlled vocabulary')
        entries=m['materials'] if vocab=='materials' else v['vocabularies'][vocab]
        action=d['action']; raw=d['original_value']
        if action=='REJECT': pass
        elif action=='MAP_TO_EXISTING':
            e=next(e for e in entries if e['code']==d['canonical_code'])
            if key(raw) not in index(entries): e['aliases'].append(raw)
            elif index(entries)[key(raw)]!=e['code']: raise ValueError('Alias already mapped differently')
        elif action in {'APPROVE_NEW_VALUE','MODIFY_AND_APPROVE'}:
            if key(raw) in index(entries): raise ValueError('Already recognized')
            e={'code':d['canonical_code'],'aliases':[raw]}
            if vocab=='materials': e.update(family=d['family'],natural=d['natural'])
            entries.append(e)
        else: raise ValueError('Unknown action')
        validate(r,v,m);audit.append(copy.deepcopy(d))
    if decisions: v['version']+=1;m['version']+=1
    return v,m,{'base_sha256':base,'result_sha256':digest([r,v,m]),'decisions':audit}

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--config',required=True);ap.add_argument('--decisions',required=True);ap.add_argument('--output',required=True);args=ap.parse_args()
    r,v,m=load_registry(args.config)
    decisions=json.loads(Path(args.decisions).read_text());v,m,audit=apply(r,v,m,decisions)
    p=Path(args.output);p.mkdir(parents=True,exist_ok=False)
    for name,obj in [('manufacturer_attribute_registry_v1.json',r),('attribute_vocabularies_v1.json',v),('material_taxonomy_v1.json',m),('vocabulary_approval_audit.json',audit)]:
        (p/name).write_text(json.dumps(obj,indent=2)+'\n')
    (p/'manufacturer_attribute_registry.schema.json').write_bytes((Path(args.config)/'manufacturer_attribute_registry.schema.json').read_bytes())
    print('New snapshot written:',p)
