import unittest,json,os
from pathlib import Path
from manufacturer_rag.claim_classification import *
class Tests(unittest.TestCase):
 def setUp(self):self.c={'chunk_id':'x','content_format':'TEXT','source_content':'Foam. Foam. Cools.'}
 def response(self,*pairs):return {'statements':[{'quote':q,'classification':k,'reason':'test'} for q,k in pairs]}
 def test_repeated(self):
  r=validate(self.c,self.response(('Foam. ',T),('Foam. ',T),('Cools.',B)));self.assertEqual(r['candidate_retrieval_content'],['Foam. ','Foam. ']);self.assertEqual(r['content_classification'],'MIXED_CONTENT')
 def test_omission(self):
  with self.assertRaises(ValueError):validate(self.c,self.response(('Foam. ',T),('Cools.',B)))
 def test_altered(self):
  with self.assertRaises(ValueError):validate(self.c,self.response(('foam. Foam. Cools.',T)))
 def test_unknown(self):self.assertIsNone(validate(self.c,self.response((self.c['source_content'],U)))['candidate_retrieval_content'])
 def test_table(self):
  c=dict(self.c,content_format='TABLE',source_content={'rows':[['2.5']]});s=text_of(c)
  self.assertEqual(validate(c,self.response((s,T)))['candidate_retrieval_content'],c['source_content'])
  with self.assertRaises(ValueError):validate(c,self.response((s[:2],T),(s[2:],T)))
 @unittest.skipUnless(os.getenv('CORPUS_FIXTURES'),'Set CORPUS_FIXTURES for integration')
 def test_full(self):
  p=Path(os.environ['CORPUS_FIXTURES']);s=load(p/'source_chunks_exp_2c4.json');r=load(p/'manufacturer_segmentation_review_exp_2c4.json')
  def ask(q):return {'finish_reason':'stop','raw_response':json.dumps(self.response((q['source'],U)))}
  a,b=run(s,r,ask);self.assertEqual(b['summary']['successful'],12);self.assertEqual(a,run(s,r,replay=b)[0]);self.assertTrue(all(c['restricted'] and c['retrieval_content'] is None for c in a['chunks']));self.assertEqual([c['source_content'] for c in a['chunks']],[c['source_content'] for c in s['chunks']])
