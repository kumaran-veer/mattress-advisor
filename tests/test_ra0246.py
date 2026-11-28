import unittest,json
from pathlib import Path
from agent.evidence_registry import preference_obligations
F=json.loads(Path(__file__).with_name('ra0245_replay.json').read_text())
class PreferenceObligations(unittest.TestCase):
    def gaps(self,trace=None,tools=None):
        return preference_obligations(F['evidence'],F['rows'],trace or F['trace'],F['preferences'],tools)
    def test_live_replay(self):
        g=self.gaps()
        self.assertTrue(all(x['requires_followup'] for x in g['1']))
        self.assertTrue(all(x['requires_followup'] for x in g['2']))
        self.assertFalse(g['02541M'][0]['requires_followup'])
        self.assertTrue(g['02542M'][1]['requires_followup'])
        self.assertEqual(g['02542M'][1]['state'],'POTENTIAL_CONFLICT')
    def test_targeted_miss(self):
        g=self.gaps(F['trace']+[{'tool':'search_manufacturer_knowledge','status':'OK','arguments':{'product_skus':['1']}}])
        self.assertFalse(g['1'][0]['requires_followup']); self.assertEqual(g['1'][0]['state'],'INCONCLUSIVE')
        self.assertTrue(g['2'][0]['requires_followup'])
    def test_unavailable_source(self):
        self.assertFalse(self.gaps(tools={'get_product_attributes':{}})['1'][0]['requires_followup'])
