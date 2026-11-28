import unittest
from agent.recommendation_agent import merge_correction, synthesis_schema
class CorrectionTests(unittest.TestCase):
    def test_preserve_valid(self):
        rows=[{'candidate':{'sku':s}} for s in ['A','B']]
        old={'assessments':{'A':[1],'B':[2]},'ranking_rationale':{'A':'valid','B':''},'ranked_skus':['A','B'],'alternatives':[]}
        new={'assessments':{'A':[9],'B':[3]},'ranking_rationale':{'A':'changed','B':'fixed'}}
        result=merge_correction(old,new,['B: missing ranking rationale'],rows)
        self.assertEqual(result['assessments']['A'],[1]); self.assertEqual(result['ranking_rationale']['A'],'valid'); self.assertEqual(result['ranking_rationale']['B'],'fixed')
        self.assertEqual(old['ranking_rationale']['B'],'')
    def test_schema(self):
        schema=synthesis_schema([{'candidate':{'sku':'A'}}],['cooling'])
        self.assertEqual(schema['properties']['ranking_rationale']['required'],['A'])
        self.assertIn('preference',schema['properties']['alternatives']['items']['required'])
