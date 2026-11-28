import copy, unittest
from pathlib import Path
from manufacturer_rag.approval import load,digest
from manufacturer_rag.source_ingestion import plan, reconciliation, approval_v4
from manufacturer_rag.representation_v4 import check_blocks

class SourceIngestionTests(unittest.TestCase):
    def setUp(self):
        self.source=load(Path('manifests/source_manifest_v4.json'))
        self.approved=load(Path('manifests/approved_corpus_v4.json'))
        self.pdf=Path('manufacturer_pdfs')
    def test_baseline(self):
        products,pages,excluded=plan(self.approved,self.source,self.pdf)
        self.assertEqual((len(products),len(pages),len(excluded)),(15,16,6))
        frozen=load(Path('manifests/document_representation_v4_integrated_b.json'))
        self.assertEqual(frozen['approved_manifest_sha256'],digest(self.approved))
        self.assertEqual({(p['document_id'],p['page']):p['product_skus'] for p in pages},{(p['document_id'],p['page']):p['product_skus'] for p in frozen['pages']})
        ids=[i for p in frozen['pages'] for i in check_blocks(p)]
        self.assertEqual(len(ids),541); self.assertEqual(len(set(ids)),541)
    def test_reject_mutation(self):
        a=copy.deepcopy(self.approved); a['pages'][0]['associations'][0]['product_sku']='INVALID'
        with self.assertRaises(ValueError): plan(a,self.source,self.pdf)
    def test_prepare_without_prior(self):
        c=load(Path('manifests/localized_corpus_v4.json')); r=load(Path('manufacturer_localization_review_v4.json'))
        draft,report=reconciliation.run(self.source,c,r,None,None,None,self.pdf)
        w=approval_v4.prepare(draft,report)
        self.assertFalse(w['confirm_review']); self.assertEqual(len(w['clean_pages'])+len(w['decisions']),22)
        with self.assertRaises(ValueError): approval_v4.approve(draft,report,w,self.source,self.pdf)
