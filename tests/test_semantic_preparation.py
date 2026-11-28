import json,os,unittest,copy
from pathlib import Path
from manufacturer_rag.semantic_preparation import INPUTS,prepare
from manufacturer_rag.publication_readiness import digest

class SemanticPreparationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ.get('SEMANTIC_RUN_DIR','runs/manufacturer_test_001'))
        cls.inputs=[json.loads((root/n).read_text()) for n in INPUTS]
    def test_replay_and_restrictions(self):
        before=digest(self.inputs); a=prepare(*self.inputs); self.assertEqual(a,prepare(*self.inputs));self.assertEqual(before,digest(self.inputs))
        c,s,e,d,p,w=a
        self.assertEqual(len(c['evidence_ledger']),sum(len(x['blocks']) for x in self.inputs[1]['pages']))
        self.assertTrue(all(x['restricted'] and x['retrieval_content'] is None for x in d['chunks']))
        self.assertEqual(w['structured_approval'],'PENDING_REVIEW')
        self.assertEqual(p['draft_sha256'],digest(d));self.assertEqual(p['worksheet_sha256'],digest(w))
        self.assertEqual({i for g in w['groups'] for i in g['chunk_ids']},{x['chunk_id'] for x in d['chunks'] if x['publication_disposition']=='RETRIEVAL_CANDIDATE'})
    def test_changed_structured(self):
        a=copy.deepcopy(self.inputs);a[3]['status']='APPROVED'
        with self.assertRaises(ValueError):prepare(*a)
    def test_changed_representation(self):
        a=copy.deepcopy(self.inputs);a[1]['pages'][0]['blocks'][0]['data']['text']='changed'
        with self.assertRaises(ValueError):prepare(*a)
    def test_changed_vocabulary(self):
        a=copy.deepcopy(self.inputs);a[5]['status']='changed'
        with self.assertRaises(ValueError):prepare(*a)
