import unittest
from agent.recommendation_agent import classify, advise
class Tests(unittest.IsolatedAsyncioTestCase):
    def test_classes(self):
        c={'price':'3200','currency':'USD'}; a={'status':'AVAILABLE'}; r={'budget':3000}
        self.assertEqual(classify(c,a,r,{})['category'],'RECOMMENDED_ALTERNATIVE')
        self.assertEqual(classify(c,a,{**r,'budget_flexible':False},{})['category'],'UNSUITABLE')
        self.assertEqual(classify(c,{'status':'UNKNOWN'},r,{})['category'],'UNSUITABLE')
        self.assertEqual(classify({'price':'2900','currency':'USD'},a,{'constraints':[{}]}, {})['category'],'UNVERIFIED_MATCH')
    async def test_flow(self):
        req={'size':'queen','postal_code':'77479','delivery_date':'2027-01-01','budget':3000}
        async def call(n,a):
            if n=='search_products':
                self.assertIsNone(a['budget']); return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[{'sku':s,'product_id':str(i),'product_sku':str(i),'size':'queen','price':p,'currency':'USD'} for i,s,p in [(1,'A','2900'),(2,'B','3200')]]}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':x['sku'],'status':'AVAILABLE','reason_code':'REQUESTED_DATE_FEASIBLE','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date']} for x in a['items']]}
            if n=='get_product_details': return {'product':{'id':a['product_id'],'sku':str(a['product_id'])}}
            raise AssertionError(n)
        async def plan(p,s):
            if s['phase']=='INVESTIGATION': return {'action':'finish','reason':'No preferences','unresolved_gaps':[]}
            return {'ranked_skus':['B','fake','A'],'alternatives':[{'sku':'B','evidence_refs':['T1'],'benefit':'test benefit','comparison_sku':'A'}]}
        r=await advise(req,call,plan)
        self.assertEqual([x['candidate']['sku'] for x in r['top_matches']],['A'])
        self.assertEqual([x['candidate']['sku'] for x in r['recommended_alternatives']],['B'])
    async def test_failure(self):
        async def fail(*a): raise RuntimeError()
        r=await advise({'size':'queen','postal_code':'77479','delivery_date':'2027-01-01'},fail,fail)
        self.assertEqual(r['status'],'COMMERCIAL_VALIDATION_FAILED')
