import unittest
from pathlib import Path
from manufacturer_rag.attribute_registry import load_registry, resolve, index
from manufacturer_rag.vocabulary_approval import apply,digest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config" / "manufacturer"

class Tests(unittest.TestCase):  
    def setUp(self):
        self.r, self.v, self.m = load_registry(CONFIG_DIR)
    def decision(self): return dict(base_sha256=digest([self.r,self.v,self.m]),request_id='TEST-1',reviewer='test reviewer',original_value='Buckwheat hulls',product_sku='TEST',reason='test only',evidence_ids=['test-evidence'],attribute_code='comfort_layer_materials',action='APPROVE_NEW_VALUE',canonical_code='BUCKWHEAT_HULLS',family='PLANT_MATERIAL',natural=True)
    def test_count(self): self.assertEqual(len(self.r['attributes']),22)
    def test_unknown(self): self.assertEqual(resolve(self.m['materials'],None)['status'],'UNKNOWN')
    def test_new(self): self.assertEqual(resolve(self.m['materials'],'Buckwheat hulls')['status'],'PENDING_VOCABULARY_APPROVAL')
    def test_alias(self): self.assertEqual(resolve(self.m['materials'],'memory foam')['value'],'MEMORY_FOAM')
    def test_approval(self):
        v,m,a=apply(self.r,self.v,self.m,[self.decision()]);self.assertEqual(resolve(m['materials'],'Buckwheat hulls')['value'],'BUCKWHEAT_HULLS');self.assertEqual(self.m['version'],1);self.assertEqual(m['version'],2)
    def test_stale(self):
        d=self.decision();d['base_sha256']='bad';self.assertRaises(ValueError,apply,self.r,self.v,self.m,[d])
    def test_collision(self): self.assertRaises(ValueError,index,[{'code':'A','aliases':['same']},{'code':'B','aliases':['same']}])
    def test_reject(self):
        d=self.decision();d['action']='REJECT';v,m,a=apply(self.r,self.v,self.m,[d]);self.assertEqual(resolve(m['materials'],d['original_value'])['value'],None)
    def test_map(self):
        d=self.decision();d.update(action='MAP_TO_EXISTING',original_value='viscoelastic foam',canonical_code='MEMORY_FOAM');v,m,a=apply(self.r,self.v,self.m,[d]);self.assertEqual(resolve(m['materials'],'viscoelastic foam')['value'],'MEMORY_FOAM')
if __name__=='__main__': unittest.main()
