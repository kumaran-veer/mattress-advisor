import unittest
from pathlib import Path
from manufacturer_rag.attribute_registry import load_registry
from manufacturer_rag.attribute_projection import project
from manufacturer_rag.attribute_derivation import derive
class Tests(unittest.TestCase):
    def setUp(self):
        self.r,self.v,self.m=load_registry(Path(__file__).resolve().parents[1]/'config'/'manufacturer')
        self.a=next(a for a in self.r['attributes'] if a['code']=='comfort_layer_materials')
        self.c=dict(raw_value='memory foam',unit='',size='MODEL_WIDE',component='comfort',relationship='',qualification='',evidence=[{'id':'e','quote':'memory foam'}],chunk_ids=[])
        self.b={'e':{'kind':'PDF_TEXT_BLOCK','data':{'text':'memory foam'}}}
    def test_known(self): self.assertEqual(project(self.a,self.c,self.b,{},self.v,self.m,'TARGETED')['value'],'MEMORY_FOAM')
    def test_bad_quote(self):
        self.c['evidence'][0]['quote']='invented'; self.assertRaises(ValueError,project,self.a,self.c,self.b,{},self.v,self.m,'TARGETED')
    def test_new(self):
        self.c['raw_value']='Buckwheat hulls'; self.c['evidence'][0]['quote']='Buckwheat hulls'; self.b['e']['data']['text']='Buckwheat hulls'; self.assertEqual(project(self.a,self.c,self.b,{},self.v,self.m,'TARGETED')['status'],'PENDING_VOCABULARY_APPROVAL')
    def test_derive(self):
        v=project(self.a,self.c,self.b,{},self.v,self.m,'TARGETED'); rows=[{'attribute_code':self.a['code'],'status':'KNOWN','values':[v]}]; self.assertTrue(derive('contains_memory_foam',rows,self.m)[0]['value']); self.assertEqual(derive('contains_latex',rows,self.m),[])
    def test_other(self):
        self.c['raw_value']='OTHER'; self.assertRaises(ValueError,project,self.a,self.c,self.b,{},self.v,self.m,'TARGETED')
