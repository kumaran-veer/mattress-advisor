import unittest,json
from agent import comparative_policy as p
from agent.recommendation_agent import synthesis_schema
class Comparative(unittest.TestCase):
    def setUp(self):
        self.rows=[{'product_sku':s,'category':'TOP_MATCH','candidate':{'sku':s,'price':v}} for s,v in [('A',2599),('B',999)]]
        self.idx={s:{'product_skus':[s]} for s in ('A','B')}
        self.req={'preferences':['cooling']}
        self.action={'ranked_skus':['A','B'],'assessments':{s:[{'preference':'cooling','status':'SUPPORTED','evidence_refs':[s],'evidence_basis':{'construction_documented':True,'manufacturer_benefit_claim':True,'independent_performance_evidence':False,'limitations':['No comparative measurements']}}] for s in ('A','B')},'premium_comparisons':[]}
    def errors(self): return p.validate(self.action,self.rows,self.req,{},self.idx)
    def comparison(self):
        return {'sku':'A','comparison_sku':'B','preference':'cooling','premium_justification':'JUSTIFIED','incremental_benefit':'Documented additional vented layer','reason':'Relevant to airflow preference','evidence_refs':['A'],'comparison_evidence_refs':['B']}
    def test_missing_and_unjustified(self):
        self.assertTrue(self.errors()); c=self.comparison(); c['premium_justification']='NOT_ESTABLISHED'; self.action['premium_comparisons']=[c]; self.assertTrue(self.errors())
        self.action.update(ranked_skus=['B','A'],premium_comparisons=[]); self.assertEqual(self.errors(),[])
    def test_justified_and_cross_product(self):
        self.action['premium_comparisons']=[self.comparison()]; self.assertEqual(self.errors(),[]); self.assertEqual(p.output_comparisons(self.action,self.rows)[0]['incremental_cost'],'1600')
        self.action['premium_comparisons'][0]['evidence_refs']=['B']; self.assertTrue(self.errors())
    def test_calibration(self):
        self.action.update(ranked_skus=['B','A']); self.assertEqual(self.errors(),[])
        self.action['assessments']['A'][0]['evidence_basis']['independent_performance_evidence']=True; self.assertTrue(self.errors())
    def test_schema(self):
        s=p.extend_schema(synthesis_schema(self.rows,['cooling'])); self.assertIn('premium_comparisons',s['required']); self.assertIn('evidence_basis',s['properties']['assessments']['properties']['A']['items']['required'])
