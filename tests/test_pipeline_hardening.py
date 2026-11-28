import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from manufacturer_rag import ingestion_pipeline as p
class HardeningTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root=Path(t.name); self.r=p.Run.__new__(p.Run); self.r.root=self.root; self.r.state_path=self.root/'pipeline_state.json'; self.r.state={'version':1,'completed':[],'active':'localize','hashes':{}}; self.r.commit()
    def test_invalid_sequence(self):
        self.r.state['completed']=['represent']
        with self.assertRaisesRegex(ValueError,'sequence'): self.r.check()
    def test_missing_hashes(self):
        with self.assertRaisesRegex(ValueError,'hash inventory'): self.r.check()
    def test_recover(self):
        p.save(self.root/'localized.json',{'partial':True})
        with patch.object(self.r,'check'): result=self.r.recover()
        self.assertFalse((self.root/'localized.json').exists()); self.assertTrue((Path(result['archive'])/'localized.json').exists()); self.assertIsNone(self.r.state['active'])
    def test_publication_retry(self):
        with patch.object(self.r,'publication',return_value=({}, {}, {}, {})),patch.object(p.loader,'publish',side_effect=[RuntimeError('failure'),None]):
            with self.assertRaises(RuntimeError): self.r.publish('test')
            self.assertEqual(self.r.state['publication']['status'],'PUBLICATION_UNCONFIRMED')
            with self.assertRaises(ValueError): self.r.publish('other')
            self.assertEqual(self.r.publish('test')['status'],'PUBLISHED')
