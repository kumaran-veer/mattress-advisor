import json,unittest
from pathlib import Path
from agent.evidence_registry import preference_obligations, investigation_gaps, registry
from agent.investigation_recovery import recovery_options,recovery_schema,recovery_action,dossier,ranking_metadata
F=json.loads(Path(__file__).with_name('ra0246_replay.json').read_text())
class Stabilization(unittest.TestCase):
    def test_replay_recovery(self):
        e,r,t,p=(F[k] for k in ('evidence','rows','trace','preferences'))
        o=preference_obligations(e,r,t,p)
        options=recovery_options(o,investigation_gaps(e,r,t,p),None)
        self.assertEqual(options['product_skus'],['1','2'])
        schema=recovery_schema(options)
        self.assertNotIn('action',schema['properties'])
        a=recovery_action({'tool':'search_manufacturer_knowledge','product_sku':'1','query':'motion isolation cooling','attribute_codes':[],'reason':'gap'},options)
        self.assertEqual(a['arguments']['product_skus'],['1'])
        t=t+[{'tool':a['tool'],'arguments':a['arguments'],'status':'OK'}]
        self.assertFalse(any(x['requires_followup'] for x in preference_obligations(e,r,t,p)['1']))
    def test_dossier(self):
        e,r,t,p=(F[k] for k in ('evidence','rows','trace','preferences'))
        d=dossier(registry(e,r),preference_obligations(e,r,t,p),e['T1'],r)
        self.assertTrue(any('CONVOLUTED' in v['content'].get('retrieval_text','') for v in d['02542M']['sources']))
        self.assertFalse(any(v['source_type']=='MANUFACTURER' for v in d['1']['sources']))
    def test_rank_metadata(self):
        r=[next(r for r in F['rows'] if r['product_sku']==p) for p in ['02541M','02542M','1','2']]
        m=ranking_metadata(r)
        self.assertFalse(m['3-02541M']['lowest_price_among_top_matches']); self.assertEqual(m['3-1']['rank'],3); self.assertEqual(m['3-02541M']['price_difference_to_next_rank'],'200')
