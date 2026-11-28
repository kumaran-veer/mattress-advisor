import json, unittest
from pathlib import Path
from manufacturer_rag.discovery import reconcile_content

class ContentPolicyTests(unittest.TestCase):
    def test_replay_experiments(self):
        root=Path(__file__).parent/'fixtures'
        for exp in ('a','b'):
            with self.subTest(exp=exp):
                manifest=json.loads((root/f'discovered_corpus_exp_{exp}.json').read_text())
                total=pages=0
                for doc in manifest['documents']:
                    texts=json.loads((root/(doc['file']+'.json')).read_text())
                    raw=[]
                    for old in doc['discovered_pages']:
                        r=dict(old); r['issues']=[]
                        if r['scope']=='MODEL':
                            r.update(content_type='PRODUCT_SPECIFICATION',applicability={'scope':'MODEL','candidate_models':[r['model']],'evidence':r['heading_evidence']},exclusion_reason='')
                        elif doc['vendor_id']=='KLUFT':
                            r.update(content_type='DECORATIVE',applicability={'scope':'NOT_APPLICABLE','candidate_models':[],'evidence':''},exclusion_reason='Decorative image')
                        else:
                            # Replay original erroneous IGNORE decision; validator must catch it.
                            r.update(content_type='DECORATIVE',applicability={'scope':'NOT_APPLICABLE','candidate_models':[],'evidence':''},exclusion_reason='No model identifier')
                        raw.append(r)
                    records,sections,issues=reconcile_content(doc['vendor_id'],doc['file'],raw,doc['document_context'],texts)
                    total+=sum(s['scope']=='MODEL' for s in sections);pages+=len(records)
                    if doc['vendor_id']=='KINGSDOWN':
                        self.assertIn('EXCLUSION_REQUIRES_REVIEW',records[0]['issues'])
                        self.assertIn('XTECH',records[0]['retained_content'])
                    if doc['vendor_id']=='KLUFT':
                        self.assertTrue(all(not r['issues'] for r in records if r['scope']=='IGNORE'))
                self.assertEqual((total,pages),(13,20))
    def test_optional_collection(self):
        r={'page':1,'scope':'MODEL','model':'A1','heading_evidence':'A1','content_type':'PRODUCT_SPECIFICATION','applicability':{'scope':'MODEL','candidate_models':['A1'],'evidence':'A1'}}
        _,sections,issues=reconcile_content('TEST','x.pdf',[r],{},['A1 specifications'])
        self.assertEqual(issues,[]);self.assertEqual(sections[0]['collection_override'],'UNSPECIFIED')
    def test_shared_retained(self):
        r={'page':1,'scope':'UNCERTAIN','content_type':'SHARED_TECHNOLOGY','applicability':{'scope':'UNRESOLVED','candidate_models':[],'evidence':''}}
        records,_,issues=reconcile_content('TEST','x.pdf',[r],{},['Cooling foam technology'])
        self.assertEqual(records[0]['retained_content'],'Cooling foam technology');self.assertTrue(issues)
