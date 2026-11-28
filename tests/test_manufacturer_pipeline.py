import unittest
from pathlib import Path
from manufacturer_rag.pipeline import model_key,prepare

class ManufacturerTests(unittest.TestCase):
    def test_key(self):
        self.assertEqual(model_key('Kingsdown','Silent Partner XTECH','X1F'),'KINGSDOWN:SILENT_PARTNER_XTECH:X1F')
    def test_actual_documents(self):
        import json,os
        directory=os.getenv('MANUFACTURER_PDF_DIR')
        if not directory: self.skipTest('Set MANUFACTURER_PDF_DIR to test actual PDFs')
        manifest=json.loads(Path('manifests/initial_corpus.json').read_text())
        output=prepare(manifest,Path(directory))
        self.assertEqual(len(output['models']),13)
        self.assertEqual(len(output['sections']),14)
        self.assertEqual(len(output['documents']),3)
        self.assertTrue(any(s['scope']=='COLLECTION' for s in output['sections']))
        self.assertTrue(any(s['quality_status']=='NEEDS_REVIEW' for s in output['sections']))
    def test_reject_duplicate_page(self):
        import tempfile,json,fitz
        with tempfile.TemporaryDirectory() as folder:
            d=fitz.open(); d.new_page(); d.save(str(Path(folder)/'x.pdf'))
            manifest={'documents':[{'file':'x.pdf','manufacturer':'A','collection':'B','sections':[{'page':1,'model':'C'},{'page':1,'model':'D'}]}]}
            with self.assertRaises(ValueError): prepare(manifest,Path(folder))
if __name__=='__main__': unittest.main()
