"""Vocabulary review suggestions and scoped alias resolution."""
import hashlib, json, unicodedata
from .attribute_registry import index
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

LATER_RULES={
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
def resolve(snapshot, attribute, raw, vendor=None):
    a=next(a for a in snapshot['registry']['attributes'] if a['code']==attribute)
    entries=snapshot['materials']['materials'] if a['vocabulary']=='materials' else snapshot['vocabularies']['vocabularies'][a['vocabulary']]
    matches=[x['code'] for x in snapshot['scoped_aliases'] if x['attribute']==attribute and x['vendor']==vendor and x['alias']==norm(raw)]
    return matches[0] if matches else next((x['code'] for x in snapshot['scoped_aliases'] if x['attribute']==attribute and x['vendor'] is None and x['alias']==norm(raw)), index(entries).get(norm(raw)))

