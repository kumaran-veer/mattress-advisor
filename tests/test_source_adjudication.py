import unittest
from manufacturer_rag.source_adjudication import validate,run
class Tests(unittest.TestCase):
    def setUp(self):
        self.r={'document_id':'d','page':1,'unresolved_ids':['a','b'],'chunks':[{'chunk_id':'c'}],'blocks':[{'evidence_id':x,'kind':'PDF_TEXT_BLOCK','data':{'text':x}} for x in 'ab']}
        self.d={'evidence_ids':['a','b'],'proposed_disposition':'GROUP_EVIDENCE','related_chunk_ids':[],'reason':'test'}
    def test_valid(self): self.assertEqual(validate(self.r,{'decisions':[self.d]}),[self.d])
    def test_missing(self):
        self.d['evidence_ids']=['a'];self.assertRaises(ValueError,validate,self.r,{'decisions':[self.d]})
    def test_foreign(self):
        self.d['related_chunk_ids']=['foreign'];self.assertRaises(ValueError,validate,self.r,{'decisions':[self.d]})
    def test_duplicate(self): self.assertRaises(ValueError,validate,self.r,{'decisions':[self.d,self.d]})
    def test_replay(self):
        s={'chunks':[],'evidence_ledger':[{'disposition':'UNRESOLVED_REVIEW'}]};o,a=run(s,[self.r],ask=lambda r:{'response':{'decisions':[self.d]}});o2,a2=run(s,[self.r],replay=a);self.assertEqual(o,o2);self.assertEqual(o['evidence_ledger'],s['evidence_ledger'])
    def test_failure(self):
        o,a=run({'evidence_ledger':[]},[self.r],ask=lambda r:{'response':{'decisions':[]}});self.assertEqual(a['summary']['failed_pages'],1);self.assertEqual(o['adjudication_proposals'],[])
