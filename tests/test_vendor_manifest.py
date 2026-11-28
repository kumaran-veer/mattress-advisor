import json
import tempfile
import unittest
from pathlib import Path
from manufacturer_rag.discovery import parse_source_manifest, reconcile_records, review_manifest, discover

class VendorManifestTests(unittest.TestCase):
    def test_vendor_one_to_many_and_path_guard(self):
        source={"manifest_version":3,"vendors":[{"vendor_id":"KINGSDOWN",
            "documents":[{"file":"a.pdf"},{"file":"b.pdf"}]}]}
        self.assertEqual(parse_source_manifest(source),[("KINGSDOWN","a.pdf"),("KINGSDOWN","b.pdf")])
        source["vendors"][0]["documents"].append({"file":"../secret.pdf"})
        with self.assertRaises(ValueError):parse_source_manifest(source)

    def test_reconcile_retains_warned_model(self):
        proposals=[{"page":1,"scope":"MODEL","model":"3","collection":"",
            "heading_evidence":"Graph Iced Mattress 3","visual_inspected":False,"issues":[]}]
        context={"collections":["Graph Iced"],"page_hints":[]}
        records,sections,issues=reconcile_records("HUSH","h.pdf",proposals,context,
            ["Graph Iced Mattress 3"])
        self.assertEqual(sections[0]["model"],"Graph Iced Mattress 3")
        self.assertEqual(sections[0]["validation_status"],"VALIDATED")
        self.assertEqual(sections[0]["collection_override"],"Graph Iced")

    def test_legacy_discovery_reconciliation_13_models(self):
        import pymupdf
        base=Path(__file__).parent/"fixtures"
        legacy=base/"discovery_0.json"
        if not legacy.exists():self.skipTest("Previous discovery report not available")
        previous=json.loads(legacy.read_text())
        contexts={
          "HUSH":{"collections":["Graph Iced"],"page_hints":[]},
          "KINGSDOWN":{"collections":["Silent Partner XTECH"],"page_hints":[
              {"page":1,"scope":"COLLECTION","collection":"Silent Partner XTECH"}]},
          "KLUFT":{"collections":["Prestige","Grandeur"],"page_hints":[
              {"page":p,"collection":"Prestige" if p<7 else "Grandeur"}
              for p in (1,3,5,7,9,11)]}
        }
        total=0
        for doc in previous["documents"]:
            vendor=doc["manufacturer"].split(",")[0].upper()
            pdf_path=base/(doc["file"]+".json")
            if not pdf_path.exists():self.skipTest(f"Missing {pdf_path}")
            texts=json.loads(pdf_path.read_text())
            proposals=[]
            for old in doc["discovered_pages"]:
                proposal={k:old.get(k) for k in
                    ("page","scope","collection","model","heading_evidence","visual_inspected")}
                proposal["issues"]=[]
                proposals.append(proposal)
            _,sections,_=reconcile_records(vendor,doc["file"],proposals,contexts[vendor],texts)
            total+=sum(s["scope"]=="MODEL" for s in sections)
        self.assertEqual(total,13)

if __name__=="__main__":unittest.main()
