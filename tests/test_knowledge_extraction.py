import unittest, os, copy, json
from pathlib import Path
from types import SimpleNamespace as NS
from manufacturer_rag.approval import approve, worksheet, load
from manufacturer_rag.extraction import plan, validate, extract
class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.d=load(Path(__file__).parent/'fixtures/discovered_corpus_exp_c.json'); self.r=worksheet(self.d); self.r.update(reviewer='test',confirm_review=True); self.r['decisions'][0].update(decision='APPROVE_APPLICABILITY',approved_models=['X1F','X1','X2','X3'],rationale='Synthetic test'); self.pdf=Path(os.environ['MANUFACTURER_PDF_DIR']); self.a=approve(self.d,self.r,self.pdf)
    def test_plan(self):
        d,m,p=plan(self.a,self.d,self.r,self.pdf); self.assertEqual((len(d),len(m),len(p)),(3,13,14)); self.assertEqual(len(p[0]['model_keys']),4)
    def test_tampered(self):
        self.a['documents'][0]['sections'][0]['human_review']['approved_models']=['X1']; self.assertRaises(ValueError,plan,self.a,self.d,self.r,self.pdf)
    def test_validation(self):
        u=dict(topic='coils',claim_type='TECHNICAL_SPECIFICATION',size='QUEEN',statement='Queen 850 coils',evidence_quote='Queen 850 coils'); self.assertEqual(validate(u,'Queen 850 coils'),[]); u['statement']='Queen 900 coils'; self.assertIn('NUMBER_NOT_IN_QUOTE',validate(u,'Queen 850 coils')); u['size']='MODEL_WIDE'; self.assertIn('POSSIBLE_SIZE_SPECIFIC',validate(u,'Queen 850 coils'))
    def test_health(self):
        u=dict(topic='claim',claim_type='TECHNICAL_SPECIFICATION',size='MODEL_WIDE',statement='lower cortisol',evidence_quote='lower cortisol'); self.assertIn('POSSIBLE_HEALTH_CLAIM',validate(u,'lower cortisol'))
    def test_mock_extract(self):
        def create(**kw):
            text=kw['messages'][0]['content'][0]['text'].split('Source:\n',1)[1]; q=text.splitlines()[0]; u=dict(topic='test',claim_type='TECHNICAL_SPECIFICATION',size='MODEL_WIDE',statement=q,evidence_quote=q); return NS(choices=[NS(message=NS(content=json.dumps(dict(units=[u],omissions=[])),refusal=None),finish_reason='stop')])
        client=NS(chat=NS(completions=NS(create=create))); c,r=extract(self.a,self.d,self.r,self.pdf,client); self.assertEqual(len(c['chunks']),14); self.assertEqual(len(c['applicability']),17); self.assertTrue(all(x['review_status']=='PENDING_REVIEW' for x in c['chunks']))
