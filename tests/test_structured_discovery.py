import json, unittest
from pathlib import Path
from manufacturer_rag.discovery import reconcile_records, ask_json, PAGE_SCHEMA, DOCUMENT_SCHEMA
from test_discovery import FakeResponse

class StructuredTests(unittest.TestCase):
    def test_strict_request(self):
        class Client:
            def create(self, **kwargs):
                self.request=kwargs
                return FakeResponse({'scope':'MODEL','model':'A1','collection':None,'heading_evidence':'A1','uncertainty':''})
        c=Client(); c.chat=c; c.completions=c; audit=[]
        ask_json(c,'gpt-4o-mini','test',audit=audit)
        fmt=c.request['response_format']; self.assertTrue(fmt['json_schema']['strict'])
        self.assertEqual(fmt['json_schema']['schema'],PAGE_SCHEMA)
        self.assertEqual(len(audit),1)
        self.assertEqual(DOCUMENT_SCHEMA['properties']['page_hints']['items']['properties']['scope'],PAGE_SCHEMA['properties']['scope'])
    def test_latest_failure_retains_candidates(self):
        root=Path(__file__).parent/'fixtures'; manifest=json.loads((root/'discovery_2.json').read_text())
        total=pages=0
        for d in manifest['documents']:
            texts=json.loads((root/(d['file']+'.json')).read_text())
            records,sections,issues=reconcile_records(d['vendor_id'],d['file'],d['discovered_pages'],d['document_context'],texts)
            pages+=len(records); total+=sum(s['scope']=='MODEL' for s in sections)
            self.assertTrue(all(s['validation_status']=='REVIEW_REQUIRED' for s in sections))
        self.assertEqual((total,pages),(13,20))
