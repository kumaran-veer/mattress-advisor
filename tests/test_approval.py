import unittest, os, copy
from pathlib import Path
from manufacturer_rag.approval import worksheet, approve, load
class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.d=load(Path(__file__).parent/'fixtures/discovered_corpus_exp_c.json'); self.r=worksheet(self.d); self.r.update(reviewer='test reviewer',confirm_review=True); self.r['decisions'][0].update(decision='APPROVE_APPLICABILITY',approved_models=['X1F','X1','X2','X3'],rationale='Synthetic test approval only'); self.pdf=Path(os.environ['MANUFACTURER_PDF_DIR'])
    def test_approve(self):
        a=approve(self.d,self.r,self.pdf); self.assertEqual(a['review_status'],'APPROVED'); self.assertEqual(self.d['review_status'],'DRAFT')
    def test_bad_model(self):
        self.r['decisions'][0]['approved_models']=['UNKNOWN']; self.assertRaises(ValueError,approve,self.d,self.r,self.pdf)
    def test_defer(self):
        self.r['decisions'][0]['decision']='DEFER'; self.assertRaises(ValueError,approve,self.d,self.r,self.pdf)
    def test_stale(self):
        self.d['changed']=True; self.assertRaises(ValueError,approve,self.d,self.r,self.pdf)
    def test_missing(self):
        self.r['decisions']=[]; self.assertRaises(ValueError,approve,self.d,self.r,self.pdf)
