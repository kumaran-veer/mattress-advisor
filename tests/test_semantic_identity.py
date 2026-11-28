import json
import unittest
from pathlib import Path
from manufacturer_rag.discovery import reconcile_records, review_manifest

class SemanticIdentityTests(unittest.TestCase):
    def test_generic_style_is_not_a_model(self):
        raw=[{'page':1,'scope':'MODEL','model':'EUROTOP','collection':'X2','heading_evidence':'EUROTOP','issues':[]}]
        records,sections,issues=reconcile_records('TEST','x.pdf',raw,{'collections':['X2'],'page_hints':[]},['EUROTOP'])
        self.assertEqual(sections[0]['validation_status'],'REVIEW_REQUIRED')
        self.assertIn('GENERIC_MODEL_IDENTITY',sections[0]['issues'])

    def test_duplicate_models_blocked(self):
        raw=[{'page':i,'scope':'MODEL','model':'Alpha','collection':'Family','heading_evidence':'Alpha','issues':[]} for i in (1,2)]
        _,sections,_=reconcile_records('TEST','x.pdf',raw,{'collections':['Family'],'page_hints':[]},['Alpha','Alpha'])
        self.assertTrue(all('DUPLICATE_MODEL_IDENTITY' in x['issues'] for x in sections))

    def test_replay_uploaded_manifest(self):
        root=Path(__file__).parent/'fixtures'
        source=root/'discovery_1.json'
        if not source.exists():self.skipTest('User discovery JSON not available')
        import pymupdf
        manifest=json.loads(source.read_text())
        expected={'KINGSDOWN':['X1F','X1','X2','X3'],
                  'HUSH':['Graph Iced Mattress 1','Graph Iced Mattress 2','Graph Iced Mattress 3'],
                  'KLUFT':['ELYSIUM','INFINITY','CELESTIA','MAJESTY','SOPHISTICATE','NOBLE']}
        for doc in manifest['documents']:
            texts=json.loads((root/(doc['file']+'.json')).read_text())
            _,sections,issues=reconcile_records(doc['vendor_id'],doc['file'],doc['discovered_pages'],doc['document_context'],texts)
            models=[s['model'] for s in sections if s['scope']=='MODEL']
            self.assertEqual(models,expected[doc['vendor_id']])
            if doc['vendor_id']=='KINGSDOWN':
                self.assertTrue(all(s['validation_status']=='REVIEW_REQUIRED' for s in sections))
                self.assertTrue(all(s['collection_override']=='UNSPECIFIED' for s in sections))
            else:
                self.assertTrue(all(s['validation_status']=='VALIDATED' for s in sections))
