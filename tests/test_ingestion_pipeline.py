import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from manufacturer_rag import ingestion_pipeline as p

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.run=p.Run.__new__(p.Run); self.run.root=self.root; self.run.state_path=self.root/'pipeline_state.json'; self.run.state={'completed':[],'hashes':{},'active':None}; self.run.commit()
    def test_pause_resume_and_no_repeat(self):
        stages=[('prepare_source',('source_review.json',)),('approve_source',('approved.json',)),('prepare_vocabulary',('vocabulary_review.json',)),('reconcile',('reconciled.json',)),('semantic',('publication_review.json',)),('approve_publication',('publication_approval_report.json',))]
        calls=[]
        def execute(stage,names):
            calls.append(stage)
            for n in names:p.save(self.root/n,{})
        with patch.object(p,'STAGES',stages),patch.object(self.run,'check'),patch.object(self.run,'execute',side_effect=execute):
            for n,review in [('source_review.json',{'confirm_review':True}),('vocabulary_review.json',{'status':'REVIEWED'}),('publication_review.json',{'structured_approval':'APPROVED_ELIGIBLE_VALUES'})]:
                self.assertEqual(self.run.advance()['status'],'WAITING_FOR_REVIEW'); p.save(self.root/n,review)
            self.assertEqual(self.run.advance()['status'],'APPROVED_NOT_PUBLISHED'); self.run.advance()
        self.assertEqual(calls,[s for s,_ in stages]); self.assertIn('source_review.json',self.run.state['hashes'])
    def test_partial_output_blocks(self):
        p.save(self.root/'localized.json',{})
        with patch.object(self.run,'check'),self.assertRaisesRegex(ValueError,'Uncommitted'):
            self.run.advance()
    def test_failure_not_completed(self):
        with patch.object(self.run,'check'),patch.object(self.run,'execute',side_effect=ValueError('test failure')),self.assertRaisesRegex(ValueError,'test failure'):
            self.run.advance()
        self.assertEqual(p.read(self.run.state_path)['completed'],[]); self.assertEqual(p.read(self.run.state_path)['error'],'test failure')
    def test_changed_artifact(self):
        p.save(self.root/'x.json',{}); self.run.state['hashes']['x.json']=p.digest({'changed':True})
        self.run.state.update(version=1,hashes={'pipeline_manifest.json':p.digest({'changed':True}),'pipeline_vocabulary.json':p.digest({})}); p.save(self.root/'pipeline_manifest.json',{}); p.save(self.root/'pipeline_vocabulary.json',{})
        with self.assertRaisesRegex(ValueError,'Changed artifact'):self.run.check()
    def test_publication_requires_complete(self):
        with patch.object(self.run,'check'),self.assertRaisesRegex(ValueError,'Run not approved'):self.run.publication()
    def test_actual_replay(self):
        root=Path(os.environ.get('PIPELINE_REPLAY_DIR','runs/manufacturer_test_001'))
        if not root.exists(): self.skipTest('Historical run not present')
        result=p.replay(root,Path('manifests/source_manifest_v4.json'),Path('manufacturer_pdfs'),Path('manifests/approved_vocabulary_snapshot_h36b.json'))
        self.assertEqual(result['status'],'PASSED'); self.assertEqual(result['counts']['approved_values'],335)
