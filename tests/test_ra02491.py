import unittest,json
from agent.recommendation_agent import synthesis_schema,advise
from agent.comparative_policy import extend_schema
class Schema(unittest.TestCase):
    def test_multi_candidate_schema(self):
        from jsonschema import Draft202012Validator
        rows=[{'candidate':{'sku':str(i)}} for i in range(10)]
        schema=extend_schema(synthesis_schema(rows,['cooling','motion isolation']))
        Draft202012Validator.check_schema(json.loads(json.dumps(schema)))
        for v in schema['properties']['assessments']['properties'].values():
            self.assertEqual(v['items']['required'].count('evidence_basis'),1)
    def test_extension_idempotent(self):
        s=extend_schema(synthesis_schema([{'candidate':{'sku':'A'}}],[]))
        before=json.dumps(s); extend_schema(s); self.assertEqual(before,json.dumps(s))
class Diagnostics(unittest.IsolatedAsyncioTestCase):
    async def test_synthesis_error(self):
        req={'size':'queen','postal_code':'77479','delivery_date':'2027-01-01','budget':3000,'preferences':['cooling']}
        async def call(n,a):
            if n=='search_products': return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[{'sku':'A','product_id':'1','product_sku':'1','size':'queen','price':'2900','currency':'USD'}]}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':'A','status':'AVAILABLE','reason_code':'REQUESTED_DATE_FEASIBLE','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date']}]}
            raise AssertionError(n)
        async def plan(p,s):
            if s['phase']=='INVESTIGATION': return {'action':'finish','reason':'No tools','unresolved_gaps':['cooling']}
            raise ValueError('Invalid schema sk-secret123')
        r=await advise(req,call,plan,tool_schemas={},comparative_enforcement=True)
        self.assertEqual(r['ranking_mode'],'COMMERCIAL_FALLBACK')
        self.assertEqual(r['synthesis_errors'][0]['message'],'Invalid schema [REDACTED]')
        self.assertEqual(r['synthesis_attempts'][0]['status'],'ERROR')
        self.assertEqual(r['investigation_stop'],'PLANNER_FINISHED')
