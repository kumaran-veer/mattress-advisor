import unittest
from agent.recommendation_agent import INVESTIGATION,SYNTHESIS
from agent.investigation_recovery import dossier
class Policies(unittest.TestCase):
    def test_policies(self):
        for prompt in (INVESTIGATION,SYNTHESIS):
            self.assertIn('not independent corroboration',prompt)
            self.assertIn('Do not upsell without a valid',prompt)
            self.assertIn('semantic evidence alone',prompt)
    def test_shared_provenance(self):
        rows=[{'product_sku':'A','category':'TOP_MATCH','candidate':{'sku':'a','product_id':1,'price':'2599'}},{'product_sku':'B','category':'TOP_MATCH','candidate':{'sku':'b','product_id':2,'price':'999'}}]
        index={'T3:A':{'product_skus':['A'],'source_type':'STRUCTURED','content':{'attributes':{'motion':{'values':[{'evidence':[{'document_id':'D'}]}]}}}},'chunk':{'product_skus':['A'],'source_type':'MANUFACTURER','content':{'document_id':'D'}}}
        d=dossier(index,{}, {},rows)
        self.assertEqual(d['A']['original_document_groups'],{'D':['T3:A','chunk']})
        self.assertEqual(d['A']['cheaper_eligible_comparisons'][0]['incremental_cost'],'1600')
