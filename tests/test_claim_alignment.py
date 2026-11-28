import unittest, os
from pathlib import Path
from manufacturer_rag.claim_alignment import align,run
from manufacturer_rag.claim_classification import load
class Tests(unittest.TestCase):
    def test_whitespace(self):
        self.assertEqual(align(' A\n  B\nC  ',['A B','C']),[[0,6],[6,10]])
    def test_alterations(self):
        for source,quotes in [('15',['1 5']),('15',['1','5']),('1 5',['15']),('2.5',['25']),('Not compatible',['compatible']),('A B',['B','A']),('A A',['A']),('1/2”',['1/2'])]:
            with self.subTest(source=source,quotes=quotes),self.assertRaises(ValueError):align(source,quotes)
    def test_repeated(self):
        self.assertEqual(align('Foam\nFoam',['Foam','Foam']),[[0,4],[4,9]])
    def test_full(self):
        root=Path(os.environ['CORPUS_FIXTURES']); args=[load(root/(n+'.json')) for n in ['source_chunks_exp_2c4','manufacturer_segmentation_review_exp_2c4','source_chunks_exp_2c5','manufacturer_claim_review_exp_2c5']]
        a,b=run(*args);self.assertEqual((a,b),run(*args));self.assertEqual(b['summary']['structurally_valid'],12);self.assertEqual(b['summary']['recovered'],6)
        for x,y in zip(a['chunks'],args[0]['chunks']):
            self.assertEqual(x['source_content'],y['source_content']);self.assertEqual(x['chunk_id'],y['chunk_id']);self.assertIsNone(x['retrieval_content']);self.assertIsNone(x.get('candidate_retrieval_content'));self.assertTrue(x['restricted']);self.assertEqual(x['approval_status'],'PENDING_REVIEW')
            if x.get('statement_classifications') and x['content_format']=='TEXT':self.assertEqual(''.join(s['source_text'] for s in x['statement_classifications']),x['source_content'])
