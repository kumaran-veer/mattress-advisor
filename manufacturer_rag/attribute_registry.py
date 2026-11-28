"""Offline registry validation and exact approved-alias resolution."""
import json, re, unicodedata
from pathlib import Path
from jsonschema import Draft202012Validator

def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def key(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())

def index(entries):
    result={}; codes=set()
    for e in entries:
        c=e['code']
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*',c) or c in codes or c in {'UNKNOWN','NOT_APPLICABLE'}: raise ValueError('Invalid or duplicate code: '+c)
        codes.add(c)
        if not isinstance(e['aliases'],list): raise ValueError('Aliases must be a list')
        for alias in [c,*e['aliases']]:
            k=key(alias)
            if not k or (k in result and result[k]!=c): raise ValueError('Ambiguous alias: '+alias)
            result[k]=c
    return result

def load_registry(directory):
    p=Path(directory)
    r=load(p/'manufacturer_attribute_registry_v1.json')
    Draft202012Validator(load(p/'manufacturer_attribute_registry.schema.json')).validate(r)
    v=load(p/'attribute_vocabularies_v1.json'); m=load(p/'material_taxonomy_v1.json')
    validate(r,v,m)
    return r,v,m

def validate(r,v,m):
    attrs={a['code']:a for a in r['attributes']}
    if len(attrs)!=22 or sum(a['assessment']=='derived' for a in attrs.values())!=4: raise ValueError('Expected 22 unique attributes, four derived')
    voc={**v['vocabularies'],'materials':m['materials']}
    for entries in voc.values(): index(entries)
    for e in m['materials']:
        if not isinstance(e['family'],str) or not e['family'].strip() or not (e['natural'] is None or type(e['natural']) is bool): raise ValueError('Invalid material metadata')
    for a in attrs.values():
        if a['vocabulary'] and a['vocabulary'] not in voc: raise ValueError('Unknown vocabulary')
        if a['assessment']=='derived' and (not a['dependencies'] or any(d not in attrs or attrs[d]['assessment']!='direct' for d in a['dependencies'])): raise ValueError('Invalid dependencies')
        if a['assessment']=='direct' and a['dependencies']: raise ValueError('Unexpected dependencies')

def resolve(entries, raw):
    if raw is None or not raw.strip(): return {'status':'UNKNOWN','value':None}
    code=index(entries).get(key(raw))
    return {'status':'RECOGNIZED' if code else 'PENDING_VOCABULARY_APPROVAL','value':code,'original_value':raw}

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--config',required=True);args=ap.parse_args()
    r,v,m=load_registry(args.config)
    print('PASS: 22 attributes, 18 direct, 4 derived; vocabulary aliases validated.')
