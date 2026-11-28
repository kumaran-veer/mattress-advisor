import unittest
from pathlib import Path
from manufacturer_rag.attribute_registry import load_registry
from manufacturer_rag.h21d import registry_draft, process, SCHEMA
from manufacturer_rag.h21_derivation import derive
class Tests(unittest.TestCase):
    def setUp(self):
        self.r,self.v,self.m=registry_draft(load_registry(Path(__file__).resolve().parents[1]/'config'/'manufacturer'))
    def candidate(self,code,raw,quote,**kw):
        a=next(x for x in self.r['attributes'] if x['code']==code)
        c=dict(raw_value=raw,unit='',size=None,applicability='MODEL_WIDE',component='',relationship='',qualification='',material_role='UNKNOWN',material_subtype='UNKNOWN',evidence=[dict(id='e',quote=quote)],chunk_ids=[]); c.update(kw)
        return process(a,c,{'e':dict(kind='PDF_TEXT_BLOCK',data=dict(text=quote))},{},self.v,self.m,'TARGETED')
    def test_latex(self): self.assertEqual(self.candidate('comfort_layer_materials','latex','Graphite infused latex')[0]['value'],'LATEX')
    def test_natural(self):
        vals=self.candidate('comfort_layer_materials','latex','Natural latex',material_subtype='NATURAL'); self.assertTrue(derive('contains_natural_materials',[dict(attribute_code='comfort_layer_materials',status='KNOWN',values=vals)],self.m)[0]['value'])
    def test_unknown_subtype(self): self.assertEqual(self.candidate('comfort_layer_materials','latex','latex',material_subtype='NATURAL')[0]['material_subtype'],'UNKNOWN')
    def test_new(self): self.assertEqual(self.candidate('comfort_layer_materials','buckwheat hulls','buckwheat hulls')[0]['status'],'PENDING_VOCABULARY_APPROVAL')
    def test_size(self): self.assertRaises(ValueError,self.candidate,'coil_count','1451','King 1451',relationship='PERIMETER')
    def test_count(self): self.assertEqual(self.candidate('coil_count','1451','King 1451',size='KING',applicability='SIZE_SPECIFIC',relationship='PERIMETER')[0]['value'],1451)
    def test_wrong_size(self): self.assertRaises(ValueError,self.candidate,'coil_count','1451','King 1451',size='QUEEN',applicability='SIZE_SPECIFIC',relationship='PERIMETER')
    def test_foundation(self): self.assertRaises(ValueError,self.candidate,'foundation_requirements','true','adjustable base friendly',relationship='COMPATIBLE')
    def test_infusion(self): self.assertEqual(self.candidate('cooling_construction_features','graphite','graphite infused latex')[0]['value'],'GRAPHITE_INFUSION')
    def test_false(self): self.assertRaises(ValueError,self.candidate,'zoned_support','false','foam')
    def test_compound(self):
        vals=self.candidate('comfort_layer_materials','Graphite and Copper infused Latex','Graphite and Copper infused Latex',material_subtype='BLENDED')
        self.assertEqual({v['value'] for v in vals},{'LATEX','GRAPHITE','COPPER'})
        self.assertEqual(next(v for v in vals if v['value']=='LATEX')['material_subtype'],'UNKNOWN')
    def test_swapped_count(self):
        self.assertRaises(ValueError,self.candidate,'coil_count','1451','King 1451 | Queen 1356',size='QUEEN',applicability='SIZE_SPECIFIC',relationship='PERIMETER')
    def test_wood(self):
        self.assertEqual(self.candidate('foundation_requirements','wood','Wood foundation',relationship='COMPATIBLE')[0]['relationship'],'OFFERED')
