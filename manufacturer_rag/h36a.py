"""Consolidate review requests without changing facts or vocabulary."""
import argparse,json
from pathlib import Path
from collections import Counter,defaultdict
from .h33 import digest,norm,grouping

RULES={
('coil_system_type','individually wrapped coils'):('MAP_TO_EXISTING','POCKETED','Explicit individually wrapped coils.'),
('coil_system_type','pocket coil'):('MAP_TO_EXISTING','POCKETED','Explicit pocket coil construction.'),
('top_style','eurotop'):('MAP_TO_EXISTING','EURO_TOP','Spelling variant.'),
('edge_support_construction','foam encased'):('MAP_TO_EXISTING','FOAM_ENCASEMENT','Explicit foam encasement; no performance assertion.'),
('cooling_construction_features','heat-releasing graphite strips'):('MAP_TO_EXISTING','GRAPHITE_STRIPS','Physical strips only; omit heat-release claim.'),
('cooling_construction_features','phase change'):('MAP_TO_EXISTING','PHASE_CHANGE_MATERIAL','Explicit phase change in fabric description.'),
('foundation_requirements','platform bases'):('MAP_TO_EXISTING','PLATFORM','Explicit platform base.'),
('foundation_requirements','lifestyle adjustable bases'):('MAP_TO_EXISTING','ADJUSTABLE','Explicit adjustable base.'),
('motion_isolation_features','individually wrapped coils'):('MAP_TO_EXISTING','INDIVIDUALLY_POCKETED_COILS','Physical construction only.'),
('motion_isolation_features','original marshall nested pocketed coil unit'):('MAP_TO_EXISTING','INDIVIDUALLY_POCKETED_COILS','Explicit pocketed coil construction only.'),
('cover_quilting_materials','polyethylene'):('APPROVE_NEW_VALUE','POLYETHYLENE','Explicit fiber composition; proposed MANUFACTURED_FIBER, natural false.'),
('motion_isolation_features','superior motion separation'):('REJECT',None,'Performance claim, not a physical feature.'),
}
def run(sources,prior,snapshot):
    if snapshot['status']!='VOCABULARY_APPROVED': raise ValueError('Expected approved snapshot')
    if {s['stage'] for s in sources}!={'2B-H.3.5A','2B-H.3.5B'}: raise ValueError('Expected H35 and H35B')
    groups=defaultdict(list); seen=set(); pairs=set(); hashes={}; base=sources[0]['draft_registry_sha256']; old={(g['attribute_code'],g['group_label']):g for g in prior['groups']}
    if snapshot['review_sha256']!=digest(prior): raise ValueError('Prior review mismatch')
    for s in sources:
        if s['status']!='DRAFT' or s['approved_vocabulary_sha256']!=digest(snapshot) or s['draft_registry_sha256']!=base: raise ValueError('Source lineage mismatch')
        hashes[s['stage']]=digest(s)
        for a in s['assessments']:
            k=(a['product_sku'],a['attribute_code'])
            if k in pairs: raise ValueError('Duplicate assessment')
            pairs.add(k)
        for r in s['vocabulary_requests']:
            rid=r['request_id']; a=r['attribute_code']; term=norm(r['original_value']); k=(a,grouping(a,term))
            if rid in seen or r['base_sha256']!=base or not r['evidence_ids'] or (r['product_sku'],a) not in pairs: raise ValueError('Invalid request')
            seen.add(rid); groups[k].append(r)
    attrs={a['code']:a for a in snapshot['registry']['attributes']}; skus={s for s,a in pairs}
    if len(skus)!=15 or pairs!={(s,a) for s in skus for a in attrs}: raise ValueError('Incomplete assessment coverage')
    items=[]
    for (a,t),rs in sorted(groups.items()):
        prev=old.get((a,t)); decision=prev['decision'] if prev else None
        suggestion=RULES.get((a,t),('DEFER',None,'Insufficient basis for safe normalization; retain source terminology.'))
        if decision: suggestion=(decision['action'],decision['canonical_code'],decision['reason'])
        if a=='overall_firmness': suggestion=('DEFER',None,'Manufacturer-specific firmness mapping requires confirmation.')
        if suggestion[0]=='MAP_TO_EXISTING':
            vocab=attrs[a]['vocabulary']; codes={v['code'] for v in snapshot['vocabularies']['vocabularies'].get(vocab,[])}
            if suggestion[1] not in codes: raise ValueError('Missing canonical code')
        items.append(dict(group_id=digest([base,a,t,sorted(r['request_id'] for r in rs)]),attribute_code=a,group_label=t,original_values=sorted({r['original_value'] for r in rs}),product_skus=sorted({r['product_sku'] for r in rs}),requests=rs,prior_decision=decision,suggestion=dict(zip(('action','canonical_code','reason'),suggestion)),decision=dict(action=None,canonical_code=None,reviewer=None,reason=None,scope=None,family=None,natural=None)))
    return dict(stage='2B-H.3.6A',status='PENDING_REVIEW',source_sha256=hashes,prior_review_sha256=digest(prior),approved_vocabulary_sha256=digest(snapshot),draft_registry_sha256=base,summary=dict(requests=len(seen),groups=len(items),prior_groups=sum(i['prior_decision'] is not None for i in items),suggestions=dict(Counter(i['suggestion']['action'] for i in items)),approved=0,llm_calls=0),groups=items)
def main():
    p=argparse.ArgumentParser();p.add_argument('--input',nargs=2,required=True);p.add_argument('--review',required=True);p.add_argument('--snapshot',required=True);p.add_argument('--output',required=True);a=p.parse_args();load=lambda p:json.loads(Path(p).read_text());x=run([load(f) for f in a.input],load(a.review),load(a.snapshot));
    with Path(a.output).open('x') as f: json.dump(x,f,indent=2,ensure_ascii=False);f.write('\n')
    print(json.dumps(x['summary'],indent=2))
if __name__=='__main__':main()
