"""Regression tests for v3 vendor-anchored, two-pass discovery."""
import json
import tempfile
import unittest
from pathlib import Path
from manufacturer_rag.discovery import discover, review_manifest


class FakeResponse:
    def __init__(self, payload):
        self.choices = [type('Choice', (), {'message': type('Message', (), {'content': json.dumps(payload)})()})()]


class FakeClient:
    def __init__(self):
        self.chat = self
        self.completions = self
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return FakeResponse({'collections': ['Silent Partner XTECH'], 'page_hints': [
                {'page': 1, 'collection': 'Silent Partner XTECH', 'model': 'X1F', 'scope': 'MODEL'}]})
        return FakeResponse({'scope': 'MODEL', 'collection': 'Silent Partner XTECH',
                             'model': 'X1F', 'heading_evidence': 'X1F', 'uncertainty': '', 'content_type':'PRODUCT_SPECIFICATION', 'applicability':{'scope':'MODEL','candidate_models':['X1F'],'evidence':'X1F'}, 'exclusion_reason':''})


class DiscoveryTests(unittest.TestCase):
    def test_draft_never_approved_and_sha_guard(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdf = pymupdf.open()
            page = pdf.new_page()
            page.insert_text((50, 50), 'X1F mattress specifications')
            pdf.save(root / 'spec.pdf')
            pdf.close()
            source_manifest = {'manifest_version': 3, 'vendors': [
                {'vendor_id': 'KINGSDOWN', 'documents': [{'file': 'spec.pdf'}]}]}
            client = FakeClient()
            manifest, errors = discover(root, source_manifest, client=client, visual='never')
            self.assertEqual(client.calls, 2, 'Document context and page discovery must both run')
            self.assertEqual(errors, [])
            self.assertEqual(manifest['review_status'], 'DRAFT')
            self.assertEqual(manifest['documents'][0]['vendor_id'], 'KINGSDOWN')
            self.assertEqual(manifest['documents'][0]['sections'][0]['model'], 'X1F')
            self.assertEqual(manifest['documents'][0]['sections'][0]['validation_status'], 'VALIDATED')
            with self.assertRaisesRegex(ValueError, 'not APPROVED'):
                review_manifest(manifest, root)
            manifest['review_status'] = 'APPROVED'
            self.assertTrue(review_manifest(manifest, root))
            (root / 'spec.pdf').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed since discovery'):
                review_manifest(manifest, root)


if __name__ == '__main__':
    unittest.main()
