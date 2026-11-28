import unittest, copy
from manufacturer_rag.h33 import run, norm
class ReviewTests(unittest.TestCase):
 def source(self):
  return {'stage':'2B-H.3.2','status':'DRAFT','draft_registry_sha256':'base','vocabulary_requests':[{'request_id':str(i),'base_sha256':'base','attribute_code':'certifications','original_value':s,'product_sku':str(i),'evidence_ids':['e']} for i,s in enumerate(['CertiPUR-US®','CERTIPUR-US®'])]}
 def test_group(self): self.assertEqual(run(self.source())['summary']['groups'],1)
 def test_preserve(self):
  x=self.source(); y=copy.deepcopy(x); out=run(x); self.assertEqual(x,y);self.assertEqual(out['groups'][0]['requests'],x['vocabulary_requests'])
 def test_pending(self): self.assertIsNone(run(self.source())['groups'][0]['decision']['action'])
 def test_stale(self):
  x=self.source();x['vocabulary_requests'][0]['base_sha256']='bad'
  with self.assertRaises(ValueError): run(x)
 def test_duplicate(self):
  x=self.source();x['vocabulary_requests'].append(x['vocabulary_requests'][0])
  with self.assertRaises(ValueError): run(x)
 def test_attribute_boundary(self):
  x=self.source();x['vocabulary_requests'][0]['attribute_code']='other';self.assertEqual(run(x)['summary']['groups'],2)
