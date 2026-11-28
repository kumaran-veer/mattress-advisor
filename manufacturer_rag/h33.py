"""Prepare a review-only vocabulary worksheet; never mutate registry or facts."""
import argparse, hashlib, json, unicodedata
from pathlib import Path
from collections import Counter

def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def norm(s): return ' '.join(unicodedata.normalize('NFKC',s).casefold().split())
# Explicit review suggestions, not normalization rules or approvals.
RULES={
('support_core_materials','gradient wave coils'):('DEFER',None,'Coil construction does not establish metal composition.'),
('coil_system_type','xtech support system'):('DEFER',None,'Branded system does not establish coil type.'),
('edge_support_construction','transition edge'):('DEFER',None,'Branded system; review explicit coil description separately.'),
('edge_support_construction','dual reinforced-edge support coils'):('MAP_TO_EXISTING','REINFORCED_PERIMETER_COILS','Explicit reinforced edge coils.'),
('cooling_construction_features','graphite strips'):('APPROVE_NEW_VALUE','GRAPHITE_STRIPS','Physical strips, not an infusion; exclude performance claim.'),
('edge_support_construction','high density encased perimeter support'):('DEFER',None,'Encasement material not explicit.'),
('overall_firmness','luxury firm'):('DEFER',None,'Manufacturer-scoped firmness mapping requires confirmation.'),
('overall_firmness','plush'):('DEFER',None,'Manufacturer-scoped firmness mapping requires confirmation.'),
('cover_quilting_materials','seacell'):('DEFER',None,'Branded fiber; composition requires evidence.'),
('cover_quilting_materials','belgian jacquard damask'):('REJECT',None,'Fabric construction, not fiber composition.'),
('cover_quilting_materials','fr fibers'):('DEFER',None,'Fiber chemistry unspecified.'),
('cover_quilting_materials','stretch knit fr fabric'):('DEFER',None,'Fabric description does not establish composition.'),
('cooling_construction_features','graphite visco'):('DEFER',None,'Graphite presence does not establish infusion mechanism.'),
('cooling_construction_features','cool fusion graphite memory foam'):('DEFER',None,'Material name does not establish physical infusion mechanism.'),
('cooling_construction_features','evercool® fuze gel memory foam'):('DEFER',None,'Material name does not establish physical infusion mechanism.'),
('certifications','certipur-us®'):('APPROVE_NEW_VALUE','CERTIPUR_US','Certification name only; scope and independent verification unresolved.'),
}
def grouping(a,s):
    if a=='support_core_materials' and s in {'pocketed coil','pocketed coil unit','nested and zoned pocketed coil unit'}: return 'pocketed coil descriptions'
    if a=='cover_quilting_materials' and s in {'ecotemp™ cover','ecotemp™'}: return 'ecotemp cover descriptions'
    return s

def run(source):
    if source.get('stage')!='2B-H.3.2' or source.get('status')!='DRAFT': raise ValueError('Expected H.3.2 draft')
    groups={}; seen=set(); base=source['draft_registry_sha256']
    for r in source['vocabulary_requests']:
        rid=r['request_id']; a=r['attribute_code']; s=norm(r['original_value'])
        if rid in seen or r['base_sha256']!=base or not r['evidence_ids']: raise ValueError('Duplicate, stale or unsupported request')
        seen.add(rid); k=(a,grouping(a,s)); groups.setdefault(k,[]).append(r)
    items=[]
    for (a,s),rs in sorted(groups.items()):
        suggestion=RULES.get((a,s),('DEFER',None,'Requires reviewer assessment.'))
        if s=='pocketed coil descriptions': suggestion=('DEFER',None,'Coil type is known; metal composition is not explicit.')
        if s=='ecotemp cover descriptions': suggestion=('DEFER',None,'Branded cover does not establish fiber composition.')
        if a=='motion_isolation_features' and s=='nested and zoned pocketed coil unit': suggestion=('DEFER',None,'Physical pocketed coils are explicit; review feature mapping without performance inference.')
        items.append({'group_id':digest([base,a,s,sorted(r['request_id'] for r in rs)]),'attribute_code':a,'group_label':s,'original_values':sorted({r['original_value'] for r in rs}),'product_skus':sorted({r['product_sku'] for r in rs}),'requests':rs,'suggestion':dict(zip(('action','canonical_code','reason'),suggestion)),'decision':{'action':None,'canonical_code':None,'reviewer':None,'reason':None,'scope':None,'family':None,'natural':None}})
    return {'stage':'2B-H.3.3','status':'PENDING_REVIEW','source_sha256':digest(source),'draft_registry_sha256':base,'summary':{'requests':len(seen),'groups':len(items),'suggestions':dict(Counter(i['suggestion']['action'] for i in items)),'approved':0,'llm_calls':0},'groups':items}

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--output',required=True);a=p.parse_args();x=run(json.loads(Path(a.input).read_text()));
    with Path(a.output).open('x') as f: json.dump(x,f,indent=2,ensure_ascii=False);f.write('\n')
    print(json.dumps(x['summary'],indent=2))
if __name__=='__main__': main()
