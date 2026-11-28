import os, unittest
from pathlib import Path
from manufacturer_rag import regression_remediation as rr
from manufacturer_rag import ingestion_pipeline as ip, structured_finalization as sf

class RegressionRemediation(unittest.TestCase):
    def test_signature_scope(self):
        self.assertNotEqual(rr.signature({'value':910,'size':'TWIN'}),rr.signature({'value':910,'size':'QUEEN'}))
    @unittest.skipUnless(os.environ.get('REMEDIATION_SOURCE_RUN'),'Set REMEDIATION_SOURCE_RUN to checkpoint 3')
    def test_checkpoint(self):
        run=ip.Run(Path(os.environ['REMEDIATION_SOURCE_RUN']))
        base=Path(os.environ.get('REMEDIATION_BASELINE','regression_baseline'))
        b=ip.read(base/'structured_attributes_approved_v1.json'); r=ip.read(base/'document_representation_v4_integrated_b.json')
        self.assertEqual(rr.digest(b),rr.BASELINE_SHA); self.assertEqual(rr.digest(r),rr.REP_SHA)
        d,w,report=rr.repair(run.inputs(),b,r,run.get('vocabulary_review.json'))
        self.assertEqual((report['before_matches'],report['after_matches'],report['missing_after']),(192,274,8))
        final,_=sf.finalize([d,*run.inputs()[1:],w]); self.assertEqual(w['status'],'REVIEWED')
        for a in final['assessments']:
            if a['product_sku'] in ('02540M','02541M','02542M','02543M') and a['attribute_code']=='coil_count':
                self.assertEqual({(v['size'],v['value']) for v in a['values'] if v['status']=='KNOWN'},{('TWIN',910),('TWIN_XL',1139),('FULL',1290),('QUEEN',1518),('KING',1928)})
        self.assertTrue(all(v['approval_status']=='PENDING_REVIEW' for a in final['assessments'] for v in a['values']))
