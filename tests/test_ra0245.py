import unittest
from agent.evidence_registry import investigation_gaps
from agent.recommendation_agent import INVESTIGATION,SYNTHESIS
from test_ra0244 import F
class Sufficiency(unittest.TestCase):
    def test_shared_miss(self):
        g=investigation_gaps(F['evidence'],F['rows'],F['trace'],F['request']['preferences'])
        self.assertTrue(g['1']['requires_followup']); self.assertTrue(g['2']['requires_followup'])
        self.assertFalse(g['02541M']['requires_followup']); self.assertFalse(g['52532M']['requires_followup'])
    def test_targeted_miss_is_inconclusive(self):
        t=F['trace']+[{'tool':'search_manufacturer_knowledge','status':'OK','arguments':{'product_skus':['1']}}]
        g=investigation_gaps(F['evidence'],F['rows'],t,F['request']['preferences'])
        self.assertFalse(g['1']['requires_followup']); self.assertEqual(g['1']['state'],'INCONCLUSIVE')
    def test_structured_attempt_not_proof(self):
        t=F['trace']+[{'tool':'get_product_attributes','status':'OK','arguments':{'product_skus':['1']}}]
        g=investigation_gaps(F['evidence'],F['rows'],t,F['request']['preferences'])
        self.assertFalse(g['1']['requires_followup']); self.assertEqual(g['1']['semantic_sufficiency'],'NOT_VERIFIED')
