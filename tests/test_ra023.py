import json, unittest
from pathlib import Path
from agent.recommendation_agent import normalize_tool, advise
FIXTURE=json.loads(Path(__file__).with_name('ra023_replay.json').read_text())
class ToolReplay(unittest.IsolatedAsyncioTestCase):
    def test_exact_request(self):
        a=FIXTURE['action']; args=normalize_tool(a['tool'],a['arguments'],FIXTURE['rows'],'queen')
        self.assertEqual(args['product_skus'],['52541M','52542M','52540M','52533M','52532M','1','2'])
        self.assertEqual(args['attribute_codes'][0],'construction_type')
    def test_scope_and_codes(self):
        for args in [{'product_skus':['3-3']},{'product_skus':[{}]},{'product_skus':['1'],'attribute_codes':['imaginary']}]:
            with self.assertRaises(ValueError): normalize_tool('get_product_attributes',args,FIXTURE['rows'],'queen')
    async def test_dispatch_and_feedback(self):
        req={'size':'queen','postal_code':'77479','delivery_date':'2026-12-04','budget':3000,'budget_flexible':True,'preferences':['cooling']}
        calls=[]; steps=[]
        async def call(n,a):
            calls.append((n,a))
            if n=='search_products': return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[r['candidate'] for r in FIXTURE['rows']]}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':x['sku'],'status':'AVAILABLE','reason_code':'REQUESTED_DATE_FEASIBLE','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date']} for x in a['items']]}
            if n=='get_product_attributes': return {'products':[]}
            raise AssertionError(n)
        async def plan(p,s):
            steps.append(s)
            if len(steps)==1: return {'tool':'get_product_attributes','arguments':{'product_skus':['bogus']}}
            if len(steps)==2:
                self.assertIn('bogus',str(s['validation_feedback'])); return FIXTURE['action']
            if s["phase"]=="INVESTIGATION": return {"action":"finish","reason":"No additional evidence in fixture","unresolved_gaps":["cooling"]}
            rows=s['candidates']; return {'ranked_skus':[r['candidate']['sku'] for r in rows if r['category']=='TOP_MATCH'],'assessments':{r['candidate']['sku']:[{'preference':'cooling','status':'UNKNOWN','reason':'not established','evidence_refs':[]}] for r in rows},'ranking_rationale':{r['candidate']['sku']:'commercial fit only' for r in rows},'alternatives':[]}
        r=await advise(req,call,plan,tool_schemas={"get_product_attributes":{}})
        self.assertEqual(r['status'],'COMPLETE'); self.assertEqual(calls[2][1]['product_skus'],['52541M','52542M','52540M','52533M','52532M','1','2']); self.assertEqual(len(r['tool_validation_trace']),2); self.assertEqual(len(r['evaluations']),10)
