import copy, os, unittest
from pathlib import Path
from manufacturer_rag.structured_finalization import finalize, load_run
class FinalizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs,cls.accepted=load_run(Path(os.getenv('STRUCTURED_RUN_DIR','runs/manufacturer_test_001')),Path(os.getenv('STRUCTURED_SNAPSHOT','manifests/approved_vocabulary_snapshot_h36b.json')))
    def test_exact_replay(self):
        result,report=finalize(self.inputs,self.accepted)
        self.assertEqual(result['assessments'],self.accepted[1]['assessments'])
        self.assertTrue(report['exact_replay'])
        self.assertEqual(result['status'],'DRAFT')
    def test_changed_baseline(self):
        changed=copy.deepcopy(self.accepted); changed[1]['assessments'][0]['reason']='tampered'
        with self.assertRaises(ValueError): finalize(self.inputs,changed)
    def test_changed_review(self):
        changed=copy.deepcopy(self.inputs); changed[-1]['reviewer']='different reviewer'
        with self.assertRaises(ValueError): finalize(changed,self.accepted)
