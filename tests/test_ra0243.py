import unittest
from agent.recommendation_agent import advise, INVESTIGATION
class Recovery(unittest.IsolatedAsyncioTestCase):
    async def run_case(self, recover):
        req={'size':'queen','postal_code':'77479','delivery_date':'2027-01-01','budget':3000,'preferences':['cooling']}
        calls=[]; attempts=[]
        async def call(n,a):
            calls.append(n)
            if n=='search_products': return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[{'sku':'A','product_id':'1','product_sku':'1','size':'queen','price':'2900','currency':'USD'}]}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':'A','status':'AVAILABLE','reason_code':'REQUESTED_DATE_FEASIBLE','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date']}]}
            if n=='get_product_attributes': return {'products':[]}
            raise AssertionError(n)
        async def plan(p,s):
            if s['phase']=='INVESTIGATION':
                attempts.append(1)
                if len(attempts)==1 or not recover: raise ValueError('simulated planner error')
                if len(attempts)==2: return {'tool':'get_product_attributes','arguments':{'product_skus':['1']}}
                return {'action':'finish','reason':'No facts found','unresolved_gaps':['cooling']}
            return {'ranked_skus':['A'],'assessments':{'A':[{'preference':'cooling','status':'UNKNOWN','reason':'not established','evidence_refs':[]}]},'ranking_rationale':{'A':'commercial fit'},'alternatives':[]}
        return await advise(req,call,plan,tool_schemas={"get_product_attributes":{}}),calls,attempts
    async def test_recovery(self):
        r,c,a=await self.run_case(True)
        self.assertEqual(r['status'],'COMPLETE'); self.assertEqual(r['investigation_stop'],'PLANNER_FINISHED'); self.assertIn('get_product_attributes',c); self.assertEqual(len(r['investigation_errors']),1)
    async def test_exhaustion(self):
        r,c,a=await self.run_case(False)
        self.assertEqual(r['status'],'PARTIAL'); self.assertEqual(r['investigation_stop'],'PLANNER_ERROR'); self.assertEqual(len(a),3); self.assertEqual(r['investigation_errors'][0]['message'],'simulated planner error')
    def test_json_mode_prompt(self): self.assertIn('JSON',INVESTIGATION)
