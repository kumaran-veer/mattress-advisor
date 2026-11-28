"""Explicit promotion of reviewed non-mapping decisions; never approves facts."""
import argparse, copy, json
from pathlib import Path
from .structured_vocabulary import digest, norm, resolve
from .structured_finalization import load_run, finalize, NAMES

FIELD='non_mapping_decisions'
def require(ok,msg):
    if not ok: raise ValueError(msg)
def vendors(manifest):
    return {r['product_sku']:d['vendor_id'] for d in manifest['documents'] for r in d['registrations']}
def key(vendor,attribute,term): return (vendor,attribute,norm(term))
def promote(inputs, accepted):
    # Revalidate the complete reconciliation and human worksheet before promotion.
    finalize(inputs,accepted)
    _,parent,manifest,_,_,_,worksheet=inputs
    snap=copy.deepcopy(accepted[0]); vs=vendors(manifest)
    records={key(x['vendor'],x['attribute'],x['term']):x for x in parent.get(FIELD,[])}
    for group in worksheet['groups']:
        dec=group['decision']; a=group['attribute_code']
        for q in group['requests']:
            v=vs[q['product_sku']]; k=key(v,a,q['original_value'])
            if dec['action'] in ('REJECT','DEFER'):
                records[k]=dict(vendor=v,attribute=a,term=k[2],decision=copy.deepcopy(dec),review_sha256=digest(worksheet),reviewer=worksheet['reviewer'])
            else: records.pop(k,None)
    snap[FIELD]=[records[k] for k in sorted(records) if resolve(snap,k[1],k[2],k[0]) is None]
    snap['promotion_parent_sha256']=digest(accepted[0]); snap['version']+=1
    return snap

def prefill(worksheet,snapshot,manifest):
    """Reuse only exact manufacturer/attribute/term matches. Mixed groups remain manual."""
    w=copy.deepcopy(worksheet); vs=vendors(manifest)
    records={}
    for x in snapshot.get(FIELD,[]):
        k=key(x['vendor'],x['attribute'],x['term']); d=x['decision']
        require(k not in records and d['action'] in ('DEFER','REJECT') and d['canonical_code'] is None and d['scope'] is None and bool(d['reason']),'Invalid persisted decision')
        records[k]=d
    for g in w['groups']:
        a=g['attribute_code']; ds=[]
        for q in g['requests']:
            v=vs[q['product_sku']]; t=q['original_value']
            ds.append(None if resolve(snapshot,a,t,v) is not None else records.get(key(v,a,t)))
        if ds and ds[0] is not None and all(d==ds[0] for d in ds): g['decision']=copy.deepcopy(ds[0])
    if all(g['decision']['action'] in ('DEFER','REJECT') for g in w['groups']):
        w.update(status='REVIEWED',reviewer='SYSTEM_REUSED_REVIEWED_DECISIONS' if w['groups'] else 'SYSTEM_NO_VOCABULARY_DECISIONS_REQUIRED')
    return w

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--run-dir',type=Path,required=True); p.add_argument('--snapshot',type=Path,required=True); p.add_argument('--output',type=Path,required=True); a=p.parse_args()
    s=promote(*load_run(a.run_dir,a.snapshot))
    with a.output.open('x',encoding='utf-8') as f: json.dump(s,f,indent=2,ensure_ascii=False)
    print(json.dumps({'version':s['version'],'persisted_decisions':len(s[FIELD]),'sha256':digest(s)},indent=2))
if __name__=='__main__': main()
