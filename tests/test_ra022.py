import unittest
from agent.recommendation_agent import advise, assessment_errors, alternative_errors
class Regression(unittest.IsolatedAsyncioTestCase):
    async def test_repair(self):
        req={'size':'queen','postal_code':'77479','delivery_date':'2027-01-01','budget':3000,'preferences':['cooling']}
        async def call(n,a):
            if n=='search_products': return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[{'sku':s,'product_id':s,'product_sku':s,'size':'queen','price':p,'currency':'USD'} for s,p in [('A','2900'),('B','3100')]]}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':x['sku'],'status':'AVAILABLE','reason_code':'REQUESTED_DATE_FEASIBLE','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date']} for x in a['items']]}
            if n=='search_manufacturer_knowledge': return {'results':[]}
            raise AssertionError(n)
        steps=[]
        async def plan(p,s):
            steps.append(s)
            entry={'preference':'cooling','status':'UNKNOWN','evidence_refs':[],'reason':'not established'}
            if s['phase']=='INVESTIGATION':
                if len(steps)==1: return {'tool':'search_manufacturer_knowledge','arguments':{'query':'cooling','product_skus':['A','B']},'reason':'model facts missing'}
                if len(steps)==2: return {'action':'finish','reason':'No evidence found','unresolved_gaps':['cooling']}
                if len(steps)==3:
                    self.assertTrue(s['validation_feedback']); return {'tool':'search_manufacturer_knowledge','arguments':{'query':'cooling','product_skus':['A']}}
                return {'action':'finish','reason':'No evidence found','unresolved_gaps':['cooling']}
            if s['phase']=='SYNTHESIS': return {'ranked_skus':['A'],'assessments':{'A':[entry]},'ranking_rationale':{'A':'within budget'}}
            self.assertTrue(any('B:' in x for x in s['validation_feedback']))
            return {'ranked_skus':['A'],'assessments':{'A':[entry],'B':[entry]},'ranking_rationale':{'A':'changed','B':'over budget'},'alternatives':[]}
        r=await advise(req,call,plan)
        self.assertEqual(r['status'],'COMPLETE'); self.assertEqual(len(r['validation_trace']),1); self.assertFalse(r['personalization_complete']); self.assertEqual(r['top_matches'][0]['ranking_rationale'],'within budget'); self.assertEqual(len(r['correction_trace']),1)
        async def repeat(p,s):
            if s['phase']=='INVESTIGATION': return {'action':'finish','reason':'No evidence','unresolved_gaps':['cooling']}
            return {'ranked_skus':['A']}
        r=await advise(req,call,repeat)
        self.assertEqual(len(r['validation_trace']),4); self.assertFalse(r['personalization_complete'])
    def test_irrelevant_alternative(self):
        rows=[{'candidate':{'sku':'A'},'category':'TOP_MATCH'},{'candidate':{'sku':'B'},'category':'RECOMMENDED_ALTERNATIVE'}]
        self.assertTrue(alternative_errors({'alternatives':[{'sku':'B','comparison_sku':'A','preference':'softness'}]},rows,{'preferences':['cooling']}))
