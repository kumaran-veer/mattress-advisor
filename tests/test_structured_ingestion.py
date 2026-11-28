import json, os, unittest
from pathlib import Path
from manufacturer_rag.structured_ingestion import extract, check_discovery
from manufacturer_rag.semantic_extraction_v4 import extract as discover
from manufacturer_rag.vocabulary_approval import digest
from types import SimpleNamespace as NS
from unittest.mock import patch
class StructuredIngestionTest(unittest.TestCase):
    def inputs(self):
        p=Path(os.getenv('MANUFACTURER_RUN_DIR','runs/manufacturer_test_001'))
        load=lambda x:json.loads(x.read_text())
        return [*(load(p/n) for n in ('approved.json','representation.json','representation_report.json')),load(Path(os.getenv('MANUFACTURER_VOCABULARY','manifests/approved_vocabulary_snapshot_h36b.json')))]
    def discovery(self, inputs):
        def mock(client,model,prompt,**kwargs):
            data=json.loads(prompt.split('Evidence:\n')[-1]); b=data['blocks'][0]
            return {'units':[{'topic':'mock','attribute':'OTHER','claim_type':'TECHNICAL_SPECIFICATION','size':'MODEL_WIDE','statement':'Mock specification','evidence_ids':[b['evidence_id']]}],'coverage':[]}
        with patch('manufacturer_rag.semantic_extraction_v4.ask_json',mock):
            c,r=discover(*inputs[:3],None)
        r['knowledge_sha256']=digest(c)
        check_discovery(*inputs[:3],c,r)
        return c,r
    def test_two_phases(self):
        inputs=self.inputs(); c,r=self.discovery(inputs)
        # Simulate accepted discovery units, not a test of semantic accuracy.
        for ch in c['chunks']: ch['issues']=[]
        def ask(prompt,schema):
            return {'assessments':[{'attribute_code':a['code'],'candidates':[],'reason':'mock'} for a in json.loads(prompt.split('\n')[-1])['attributes']]}
        result=extract(*inputs,ask,c)
        self.assertEqual(result['summary']['assessments'],330)
        self.assertEqual(result['summary']['statuses'],{'UNKNOWN':330})
        self.assertEqual(result['summary']['failed_calls'],0)
        self.assertEqual({x['phase'] for x in result['calls']},{'PROJECTION','TARGETED'})
        self.assertEqual(result['source_sha256']['semantic'],[digest(c)])
    def test_incomplete_discovery(self):
        inputs=self.inputs(); c,r=self.discovery(inputs); r['pages_successful']-=1
        with self.assertRaises(ValueError): check_discovery(*inputs[:3],c,r)
    def test_failed_calls(self):
        inputs=self.inputs(); c,r=self.discovery(inputs)
        def ask(prompt,schema): raise ValueError('mock failure')
        result=extract(*inputs,ask,c)
        self.assertEqual(result['status'],'EXTRACTION_FAILED')
        self.assertGreaterEqual(result['summary']['failed_calls'],75)
