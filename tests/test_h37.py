import copy, unittest
from manufacturer_rag.h37 import run,digest

class Tests(unittest.TestCase):
    def setUp(self):
        self.m={'status':'APPROVED','documents':[{'registrations':[{'product_sku':'001'}]}]}
        self.s={'stage':'2B-H.3.6B','status':'VOCABULARY_APPROVED','source_sha256':{},'materials':{},'registry':{'attributes':[{'code':'material','assessment':'direct'},{'code':'contains','assessment':'derived','type':'boolean','dependencies':['material']}]}}
        v={'status':'KNOWN','approval_status':'PENDING_REVIEW','evidence':[{'id':'e','quote':'latex'}]}
        self.d={'stage':'2B-H.3.6B','status':'DRAFT','source_sha256':{},'approved_vocabulary_sha256':digest(self.s),'proposed_material_taxonomy':{},'vocabulary_review_history':[],'summary':{'statuses':{'KNOWN':2},'assessments':2,'request_resolutions':{},'events':{}},'assessments':[{'product_sku':'001','attribute_code':c,'status':'KNOWN','approval_status':'PENDING_REVIEW','values':[dict(v,**extra)]} for c,extra in [('material',{'value_id':'a'*64,'phase':'PROJECTION','value':'LATEX'}),('contains',{'phase':'DERIVED','value':True,'dependency_value_ids':['a'*64]})]]}
    def execute(self):
        return run(self.d,self.s,{'stage':'2B-H.3.6B','status':'DRAFT','result_sha256':digest(self.d),'summary':self.d['summary'],'events':[]},self.m)
    def test_success(self):
        before=copy.deepcopy(self.d); out,report=self.execute(); self.assertEqual(self.d,before); self.assertEqual(out['assessments'][0],before['assessments'][0]); self.assertEqual(report['summary']['unique_value_ids'],2); self.assertEqual(report['result_sha256'],digest(out)); self.assertEqual(self.execute(),(out,report))
    def test_orphan(self):
        self.d['assessments'][1]['values'][0]['dependency_value_ids']=['missing']; self.assertRaisesRegex(ValueError,'Orphan',self.execute)
    def test_duplicate(self):
        self.d['assessments'][0]['values']*=2; self.assertRaisesRegex(ValueError,'duplicate direct',self.execute)
    def test_missing_assessment(self):
        self.d['assessments'].pop(); self.assertRaisesRegex(ValueError,'matrix',self.execute)
    def test_approval(self):
        self.d['assessments'][0]['values'][0]['approval_status']='APPROVED'; self.assertRaisesRegex(ValueError,'approval',self.execute)
    def test_hash(self):
        self.s['materials']={'changed':True}; self.assertRaisesRegex(ValueError,'Vocabulary hash',self.execute)
    def test_negative(self):
        self.d['assessments'][1]['values'][0]['value']=False; self.assertRaisesRegex(ValueError,'negative',self.execute)
    def test_status(self):
        self.d['assessments'][0]['status']='UNKNOWN'; self.assertRaisesRegex(ValueError,'status mismatch',self.execute)
    def test_dependency_status(self):
        self.d['assessments'][0]['status']='UNKNOWN'; self.d['assessments'][0]['values'][0]['status']='REVIEW_REQUIRED'; self.assertRaisesRegex(ValueError,'dependency scope or status',self.execute)
