import copy, json, os, unittest
from pathlib import Path
from manufacturer_rag import approval_v4 as a, reconciliation
from manufacturer_rag.source_ingestion import plan

class SourceApprovalHardening(unittest.TestCase):
    def setUp(self):
        self.pdf=Path('manufacturer_pdfs')
        self.source=a.load(Path('manifests/source_manifest_v4.json'))
        c=a.load(Path('manifests/localized_corpus_v4.json')); r=a.load(Path('manufacturer_localization_review_v4.json'))
        self.d,self.r=reconciliation.run(self.source,c,r,None,None,None,self.pdf)
        p=next(p for p in self.d['pages'] if p['vendor_id']=='SERTA' and p['page']==1) if any(p['vendor_id']=='SERTA' for p in self.d['pages']) else next(p for p in self.d['pages'] if 'SERTA' in p['filename'] and p['page']==1)
        q=next(q for q in self.d['pages'] if q['document_id']==p['document_id'] and q['page']==2)
        p.update(scope='MULTI_MODEL',status='REVIEW_REQUIRED',issues=['SHARED_APPLICABILITY_REVIEW_REQUIRED'],associations=p['associations']+copy.deepcopy(q['associations']))
        self.p=p; self.sync()
    def sync(self):
        self.r['corpus_sha256']=a.digest(self.d); self.r['pages']=[{k:v for k,v in p.items() if k!='audit'} for p in self.d['pages']]
    def review(self):
        w=a.prepare(self.d,self.r); w.update(reviewer='TEST',confirm_review=True)
        for row in w['decisions']:
            sk=[x['product_sku'] for x in row['associations']]
            row.update(decision='APPROVE_EXCLUSION' if row['scope']=='IGNORE' else 'APPROVE_APPLICABILITY',approved_product_skus=sk,rationale='Test fixture review')
            if a.key(row)==a.key(self.p): row.update(decision='MODIFY_APPLICABILITY',approved_product_skus=['62691M'])
        return w
    def test_multi_to_single(self):
        out=a.approve(self.d,self.r,self.review(),self.source,self.pdf)
        p=next(p for p in out['pages'] if a.key(p)==a.key(self.p)); self.assertEqual(p['scope'],'MODEL'); self.assertEqual([x['product_sku'] for x in p['associations']],['62691M']); plan(out,self.source,self.pdf)
    def test_unknown_issue_blocks(self):
        self.p['issues'].append('LOCALIZATION_FAILED'); self.sync()
        with self.assertRaises(ValueError): a.prepare(self.d,self.r)
    def test_unregistered_blocks(self):
        w=self.review(); next(r for r in w['decisions'] if a.key(r)==a.key(self.p))['approved_product_skus']=['INVALID']
        with self.assertRaises(ValueError): a.approve(self.d,self.r,w,self.source,self.pdf)
    def test_actual_capture(self):
        root=os.getenv('E2E_DIAGNOSTIC_DIR')
        if not root: self.skipTest('Set E2E_DIAGNOSTIC_DIR to captured run')
        root=Path(root); source=a.load(root/'pipeline_manifest.json'); d,r=reconciliation.run(source,a.load(root/'localized.json'),a.load(root/'localization_report.json'),None,None,None,self.pdf)
        w=a.prepare(d,r); self.assertEqual(len(w['decisions']),8)
        self.assertTrue(any('SERTA' in x['filename'] and x['page']==1 for x in w['decisions']))
