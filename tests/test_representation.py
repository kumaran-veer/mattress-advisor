import unittest, tempfile, os, json
from pathlib import Path
from types import SimpleNamespace as NS
from manufacturer_rag.approval import load, worksheet, approve
from manufacturer_rag.representation import represent, valid_region
class RepresentationTests(unittest.TestCase):
    def test_region(self):
        r=dict(kind='TABLE',bbox=[0,0,100,100],text='',rows=[['Size','Coils'],['Queen','850']]); self.assertTrue(valid_region(r)); r['rows'].append(['King']); self.assertFalse(valid_region(r)); r['bbox']=[0,0,1001,100]; self.assertFalse(valid_region(r))
    def test_actual_pages_mock_visual(self):
        d=load(Path(__file__).parent/'fixtures/discovered_corpus_exp_c.json'); r=worksheet(d); r.update(reviewer='test',confirm_review=True); r['decisions'][0].update(decision='APPROVE_APPLICABILITY',approved_models=['X1F','X1','X2','X3'],rationale='Synthetic test'); pdf=Path(os.environ['MANUFACTURER_PDF_DIR']); a=approve(d,r,pdf)
        def create(**kw):
            self.assertEqual(kw['messages'][0]['content'][1]['type'],'image_url'); return NS(choices=[NS(finish_reason='stop',message=NS(refusal=None,content=json.dumps(dict(regions=[dict(kind='TEXT',bbox=[10,10,100,100],text='Mock transcription',rows=[])],uncertainties=[]))) )])
        with tempfile.TemporaryDirectory() as tmp:
            c,report=represent(a,d,r,pdf,Path(tmp)/'images',NS(chat=NS(completions=NS(create=create))))
            self.assertEqual(len(c['pages']),14); self.assertEqual(len(c['models']),13); self.assertEqual(len(c['pages'][0]['model_keys']),4); self.assertEqual(report['block_counts']['VISUAL_TEXT'],14); self.assertEqual(len(list((Path(tmp)/'images').glob('*.png'))),14); self.assertTrue(all(b['verification_status']=='PENDING_REVIEW' for p in c['pages'] for b in p['blocks'] if b['kind'].startswith('VISUAL_')))
    def test_recover_invalid_location(self):
        from manufacturer_rag.representation import recover_region
        r=dict(kind='TABLE',bbox=[0,1500,993,1600],text='',rows=[['COIL COUNTS'],['QUEEN','KING'],['1518','1928']])
        result=recover_region(r)
        self.assertIsNone(result['bbox']); self.assertEqual(result['rows'],r['rows'])
        self.assertIsNone(recover_region(dict(r,rows=[])))
