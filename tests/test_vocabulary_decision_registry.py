import copy, json, os, unittest
from pathlib import Path
from manufacturer_rag import vocabulary_decision_registry as r
from manufacturer_rag.structured_finalization import load_run
class RegistryTests(unittest.TestCase):
    def setUp(self):
        root=Path(os.environ.get('PIPELINE_REPLAY_DIR','runs/manufacturer_test_001'))
        if not root.exists(): self.skipTest('Historical run not present')
        self.inputs,self.accepted=load_run(root,Path('manifests/approved_vocabulary_snapshot_h36b.json'))
        self.snapshot=r.promote(self.inputs,self.accepted)
    def test_promotion(self):
        self.assertEqual(len(self.snapshot[r.FIELD]),14)
        self.assertEqual(self.snapshot['version'],4)
        self.assertEqual(self.snapshot['scoped_aliases'],self.accepted[0]['scoped_aliases'])
    def test_reuse(self):
        w=copy.deepcopy(self.inputs[-1]); w.update(status='PENDING_REVIEW',reviewer=None)
        w['groups']=[g for g in w['groups'] if g['decision']['action'] in ('DEFER','REJECT')]
        for g in w['groups']: g['decision']={'action':None}
        result=r.prefill(w,self.snapshot,self.inputs[2]); self.assertEqual(result['status'],'REVIEWED'); self.assertEqual(w['status'],'PENDING_REVIEW')
    def test_unseen(self):
        w=copy.deepcopy(self.inputs[-1]); w.update(status='PENDING_REVIEW',reviewer=None)
        g=w['groups'][0]; w['groups']=[g]; g['decision']={'action':None}; g['requests'][0]['original_value']='unseen terminology'
        self.assertEqual(r.prefill(w,self.snapshot,self.inputs[2])['status'],'PENDING_REVIEW')
    def test_tamper(self):
        a=copy.deepcopy(self.accepted); a[0]['version']=99
        with self.assertRaises(ValueError): r.promote(self.inputs,a)
