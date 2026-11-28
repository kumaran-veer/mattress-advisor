import json, os, unittest, copy
from pathlib import Path
from manufacturer_rag.knowledge_approval import run,digest
class ApprovalTests(unittest.TestCase):
    def setUp(self):
        p=Path(os.environ['CORPUS_FIXTURES']); self.args=[json.loads((p/f).read_text()) for f in ['manufacturer_knowledge_draft_v1.json','manufacturer_knowledge_approval_v1.json','manufacturer_applicability_review_v1.json','structured_attributes_final_h37.json']]
    def test_full(self):
        before=digest(self.args); d,s,w,r=run(*self.args)
        self.assertEqual(before,digest(self.args)); self.assertEqual(run(*self.args),(d,s,w,r))
        self.assertEqual((r['approved_chunks'],r['approved_associations'],r['approved_values'],r['restricted_values']),(101,110,304,84))
        for c,o in zip(d['chunks'],self.args[0]['chunks']):
            self.assertEqual(c['source_content'],o['source_content']); self.assertEqual(c['retrieval_content'],None if c['restricted'] else o['source_content'])
        for a in s['assessments']:
            for v in a['values']:
                if v['approval_status']=='APPROVED': self.assertEqual(v['status'],'KNOWN')
        self.assertEqual(d['unresolved_evidence'],self.args[0]['unresolved_evidence'])
    def test_mutation(self):
        for i in (0,1,3):
            args=copy.deepcopy(self.args); args[i]['status']='ALTERED'
            with self.assertRaises(ValueError): run(*args)
