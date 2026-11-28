import unittest,json,os
from pathlib import Path
from manufacturer_rag.source_corpus import run,rows_key
class Tests(unittest.TestCase):
 def test_blank_row(self):self.assertEqual(rows_key([['Twin','512'],['','']]),rows_key([['Twin','512']]))
 def test_decimal(self):self.assertNotEqual(rows_key([['25.']]),rows_key([['2.5']]))
 @unittest.skipUnless(os.environ.get('CORPUS_FIXTURES'),'Set CORPUS_FIXTURES to directory with frozen inputs')
 def test_full(self):
  root=Path(os.environ['CORPUS_FIXTURES']); args=[json.loads((root/(n+'.json')).read_text()) for n in ['approved_corpus_v4','document_representation_v4_integrated_b','manufacturer_representation_review_v4_integrated_b']]; a,b,c=run(*args);self.assertEqual((a,b,c),run(*args));self.assertEqual(b['pages'],16);self.assertEqual(b['evidence_blocks'],541);self.assertEqual(b['products'],15);self.assertEqual(b['llm_calls'],0)
  self.assertTrue(any('Horsehair' in x['source_content'] and x['source_content'].count('Firm Graphite')>=2 for x in a['chunks'] if x['filename'].startswith('KLUFT') and x['page']==5 and x['section_type']=='COMFORT_LAYERS'))
  self.assertEqual(sum('source_parts' in x for x in a['chunks']),4)
  self.assertTrue(all(x['restricted'] and x['retrieval_content'] is None for x in a['chunks']))
