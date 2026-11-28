import copy,json,os,unittest
from pathlib import Path
from manufacturer_rag.structured_reconciliation import worksheet,reconcile
class TestReconciliation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ.get('STRUCTURED_RUN_DIR','runs/manufacturer_test_001')); snapshot=Path(os.environ.get('STRUCTURED_SNAPSHOT','manifests/approved_vocabulary_snapshot_h36b.json'))
        load=lambda p:json.loads(p.read_text())
        cls.args=[load(root/'structured_extraction_revised.json'),load(snapshot),*[load(root/n) for n in ('approved.json','representation.json','representation_report.json','specification_discovery.json')]]
    def reviewed(self):
        w=worksheet(*self.args); w.update(status='REVIEWED',reviewer='TEST ONLY')
        for g in w['groups']: g['decision'].update(action='DEFER',reason='Offline test only')
        return w
    def test_defer_replay(self):
        w=self.reviewed(); a=reconcile(*self.args,w); b=reconcile(*self.args,w); self.assertEqual(a,b)
        rows=a[1]['assessments']; self.assertEqual(len(rows),len(self.args[0]['assessments'])); self.assertEqual(a[1]['summary']['llm_calls'],0)
        ids={v['value_id'] for r in rows for v in r['values'] if v['status']=='KNOWN'}
        for r in rows:
            for v in r['values']:
                self.assertEqual(v['approval_status'],'PENDING_REVIEW'); self.assertTrue(set(v.get('dependency_value_ids',[]))<=ids)
    def test_unreviewed(self):
        with self.assertRaises(ValueError): reconcile(*self.args,worksheet(*self.args))
    def test_mutated(self):
        w=self.reviewed(); w['groups'][0]['group_label']='tampered'
        with self.assertRaises(ValueError): reconcile(*self.args,w)
    def test_stale_snapshot(self):
        args=copy.deepcopy(self.args); args[1]['version']+=1
        with self.assertRaises(ValueError): worksheet(*args)
    def test_approved_review(self):
        root=Path(os.environ.get('STRUCTURED_RUN_DIR','runs/manufacturer_test_001'))
        w=json.loads((root/'vocabulary_review.json').read_text())
        if w['status']!='REVIEWED': self.skipTest('Reviewed worksheet required')
        snap,result,report=reconcile(*self.args,w)
        self.assertEqual(sum(result['summary']['request_resolutions'].values()),len(self.args[0]['vocabulary_requests']))
        self.assertEqual(len(result['vocabulary_request_history']),len(self.args[0]['vocabulary_requests']))
        self.assertTrue(all(q['resolution']=='DEFER' for q in result['vocabulary_requests']))
        self.assertEqual(snap['summary'],dict(__import__('collections').Counter(g['decision']['action'] for g in w['groups'])))
        vals=[v for a in result['assessments'] for v in a['values']]
        self.assertEqual(len(vals),len({v['value_id'] for v in vals}))
        self.assertTrue(all(v['approval_status']=='PENDING_REVIEW' for v in vals))
        self.assertTrue(all(v['status']!='KNOWN' for v in vals if v.get('vocabulary_disposition')=='REJECT'))
    def test_context_guards(self):
        from manufacturer_rag.structured_reconciliation import safe_mapping
        v=dict(original_value='Luxury Firm',component='',evidence=[dict(id='x',quote='Luxury Firm latex')])
        b={'x':dict(kind='PDF_TEXT_BLOCK',data=dict(text='Luxury Firm latex'))}
        self.assertFalse(safe_mapping('overall_firmness','FIRM',v,b))
        v.update(original_value='Adjustable base friendly',relationship='REQUIRED',evidence=[dict(id='x',quote='Adjustable base friendly')])
        self.assertFalse(safe_mapping('foundation_requirements','ADJUSTABLE',v,b))
