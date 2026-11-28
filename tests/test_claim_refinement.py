import unittest, os
from pathlib import Path
from manufacturer_rag import claim_refinement as r
from manufacturer_rag import claim_classification as o
class Tests(unittest.TestCase):
 def test_baseline(self):
  p=Path(os.environ['CORPUS_FIXTURES']); load=lambda n:o.load(p/n)
  m=r.evaluate(load('source_chunks_exp_2c4.json'),load('source_chunks_exp_2c6a.json'),load('claim_classification_reference_exp_2c6b_approved.json'))
  self.assertEqual(m['counts']['leaked_restricted'],489);self.assertEqual(m['counts']['correct_technical'],1414)
 def test_overlap(self):
  c={'content_format':'TEXT','source_content':'abc'}; a={'classification':o.T,'source_spans':[[0,2],[1,3]],'source_content':['ab','bc']}
  with self.assertRaises(ValueError):r.masks(c,[a],True)
 def test_noncontiguous(self):
  c={'content_format':'TEXT','source_content':'abc'}; a={'classification':o.T,'source_spans':[[0,1],[2,3]],'source_content':['a','c']}; b={'classification':o.B,'source_spans':[[1,2]],'source_content':'b'}
  self.assertEqual(r.masks(c,[a,b],True),[o.T,o.B,o.T])
