import os,json,unittest,copy
from pathlib import Path
from manufacturer_rag.publication_readiness import run
class TestReadiness(unittest.TestCase):
    def setUp(self):
        p=Path(os.environ['CORPUS_FIXTURES']);self.args=[json.loads((p/(n+'.json')).read_text()) for n in ['approved_corpus_v4','document_representation_v4_integrated_b','source_chunks_exp_2c4','manufacturer_evidence_exceptions_exp_2c4','structured_attributes_final_h37','manufacturer_segmentation_review_exp_2c4']]
    def test_full(self):
        d,r,w=run(*self.args);self.assertEqual((r['chunks'],r['candidate_associations'],r['exceptions']),(108,112,257));self.assertEqual(run(*self.args),(d,r,w));self.assertTrue(all(c['restricted'] and c['retrieval_content'] is None for c in d['chunks']));self.assertEqual([c['source_content'] for c in d['chunks']],[c['source_content'] for c in self.args[2]['chunks']]);self.assertEqual(sum(len(g['chunk_ids']) for g in w['groups']),103)
    def test_mutation(self):
        self.args[2]['chunks'][0]['source_content']='changed'
        with self.assertRaisesRegex(ValueError,'digest mismatch'):run(*self.args)
