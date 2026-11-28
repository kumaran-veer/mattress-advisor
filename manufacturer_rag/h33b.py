"""Human-reviewed vocabulary snapshot. No fact approval or source mutation."""
import argparse, copy, json
from pathlib import Path
from collections import Counter
from .h33 import run as worksheet, digest, norm
from .attribute_registry import load_registry, validate, index
from .h21d import registry_draft

def resolve(snapshot, attribute, raw, vendor=None):
    a=next(a for a in snapshot['registry']['attributes'] if a['code']==attribute)
    entries=snapshot['materials']['materials'] if a['vocabulary']=='materials' else snapshot['vocabularies']['vocabularies'][a['vocabulary']]
    matches=[x['code'] for x in snapshot['scoped_aliases'] if x['attribute']==attribute and x['vendor']==vendor and x['alias']==norm(raw)]
    return matches[0] if matches else next((x['code'] for x in snapshot['scoped_aliases'] if x['attribute']==attribute and x['vendor'] is None and x['alias']==norm(raw)), index(entries).get(norm(raw)))

def run(source, review, manifest, base, taxonomy_decision):
    expected=worksheet(source)
    clean=copy.deepcopy(review)
    if len(clean['groups'])!=len(expected['groups']): raise ValueError('Group count changed')
    for g,e in zip(clean['groups'],expected['groups']): g['decision']=e['decision']
    if clean!=expected: raise ValueError('Worksheet lineage or immutable content changed')
    if digest(manifest)!=source['source_sha256']['manifest'] or manifest['status']!='APPROVED': raise ValueError('Manifest mismatch')
    if digest(base)!=source['source_sha256']['registry']: raise ValueError('Base registry mismatch')
    r,v,m=registry_draft(base)
    if digest([r,v,m])!=source['draft_registry_sha256']: raise ValueError('Draft registry mismatch')
    if taxonomy_decision.get('action')!='APPROVE' or taxonomy_decision.get('sha256')!=digest(m) or not str(taxonomy_decision.get('reviewer') or '').strip() or not str(taxonomy_decision.get('reason') or '').strip(): raise ValueError('Explicit draft taxonomy approval required')
    vendors={p['product_sku']:d['vendor_id'] for d in manifest['documents'] for p in d['registrations']}
    attrs={a['code']:a for a in r['attributes']}; aliases={}; audit=[]
    for g in review['groups']:
        d=g['decision']; action=d['action']; a=g['attribute_code']; code=d['canonical_code']; scope=d['scope']
        if action not in {'APPROVE_NEW_VALUE','MAP_TO_EXISTING','MODIFY_AND_APPROVE','REJECT','DEFER'} or not str(d['reviewer'] or '').strip() or not str(d['reason'] or '').strip(): raise ValueError('Incomplete human decision: '+g['group_label'])
        if action in {'REJECT','DEFER'}:
            if code is not None or scope is not None: raise ValueError('Unexpected mapping for '+action)
        else:
            voc=attrs[a]['vocabulary']; entries=m['materials'] if voc=='materials' else v['vocabularies'][voc]; existing={e['code'] for e in entries}
            if action=='APPROVE_NEW_VALUE' and code in existing or action=='MAP_TO_EXISTING' and code not in existing: raise ValueError('Invalid action/code combination')
            if not isinstance(code,str) or code=='OTHER': raise ValueError('Explicit canonical code required')
            if code not in existing:
                entry={'code':code,'aliases':[]}
                if voc=='materials': entry.update(family=d['family'],natural=d['natural'])
                entries.append(entry)
            if scope not in {'GLOBAL','MANUFACTURER'}: raise ValueError('Explicit scope required')
            if a=='overall_firmness' and scope!='MANUFACTURER': raise ValueError('Firmness aliases require manufacturer scope')
            for req in g['requests']:
                raw=norm(req['original_value']); vendor=vendors[req['product_sku']] if scope=='MANUFACTURER' else None
                k=(a,vendor,raw); old=index(entries).get(raw)
                if old and old!=code: raise ValueError('Existing canonical/global alias collision')
                for (aa,vv,rr),cc in aliases.items():
                    if aa==a and rr==raw and (vv==vendor or vv is None or vendor is None) and cc!=code: raise ValueError('Alias collision')
                aliases[k]=code
        audit.append({'group_id':g['group_id'],'decision':copy.deepcopy(d),'request_ids':[q['request_id'] for q in g['requests']]})
    validate(r,v,m)
    return {'stage':'2B-H.3.3B','status':'VOCABULARY_APPROVED','version':1,'source_sha256':digest(source),'review_sha256':digest(review),'taxonomy_decision':taxonomy_decision,'registry':r,'vocabularies':v,'materials':m,'scoped_aliases':[dict(attribute=a,vendor=b,alias=c,code=d) for (a,b,c),d in aliases.items()],'audit':audit,'summary':dict(Counter(x['decision']['action'] for x in audit))}

def main():
    p=argparse.ArgumentParser()
    for k in ['input','review','manifest','config','taxonomy-decision','output']: p.add_argument('--'+k,required=True)
    a=p.parse_args(); load=lambda p:json.loads(Path(p).read_text()); x=run(load(a.input),load(a.review),load(a.manifest),load_registry(a.config),load(a.taxonomy_decision))
    with Path(a.output).open('x') as f: json.dump(x,f,indent=2,ensure_ascii=False); f.write('\n')
    print(json.dumps(x['summary'],indent=2))
if __name__=='__main__': main()
