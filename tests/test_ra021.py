import unittest
from agent.recommendation_agent import advise
from agent.bigcommerce_catalog import BigCommerceCatalogAdapter
from mcp_server.bigcommerce_tools import search_products_data
class Tests(unittest.IsolatedAsyncioTestCase):
    def test_catalog(self):
        calls=[]
        def transport(path,params):
            calls.append(path)
            if path=='/catalog/products': return {'data':[{'id':1,'sku':'001','name':'Mattress','price':100,'custom_fields':[{'name':'Firmness','value':'Firm'}]}]}
            if path.endswith('/variants'): return {'data':[{'sku':'unrelated','option_values':[{'option_display_name':'Size','label':'Queen'}]}]}
            raise AssertionError(path)
        a=BigCommerceCatalogAdapter('abc','test',transport)
        r=search_products_data('queen','77479',adapter=a)
        self.assertEqual(r['candidates'][0]['product_sku'],'001')
        self.assertEqual(len(calls),2)
    async def test_enrichment(self):
        req={'size':'queen','postal_code':'77479','delivery_date':'2027-01-01','budget':3000,'preferences':['cooling']}
        calls=[]; steps=[]
        async def call(n,a):
            calls.append(n)
            if n=='search_products': return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[{'sku':s,'product_id':s,'product_sku':s,'size':'queen','price':'2900','currency':'USD'} for s in ['A','B']], 'product_evidence':{'A':{'raw_custom_fields':['noise'],'canonical':{}},'B':{'canonical':{}}}}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':s,'status':'AVAILABLE' if s=='A' else 'UNKNOWN','reason_code':'REQUESTED_DATE_FEASIBLE' if s=='A' else 'SKU_NOT_FOUND','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1 if s=='A' else None,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date'] if s=='A' else None} for s in ['A','B']]}
            if n=='search_manufacturer_knowledge': return {'results':[]}
            raise AssertionError(n)
        async def plan(p,s):
            self.assertEqual([r['candidate']['sku'] for r in s['candidates']],['A']); self.assertNotIn('raw_custom_fields',str(s['evidence'])); steps.append(1)
            if len(steps)==1: return {'ranked_skus':['A']}
            if len(steps)==2: return {'tool':'search_manufacturer_knowledge','arguments':{'query':'cooling','product_skus':['A']},'reason':'missing evidence'}
            if s['phase']=='INVESTIGATION': return {'action':'finish','reason':'No evidence found','unresolved_gaps':['cooling']}
            return {'ranked_skus':['A'],'assessments':{'A':[{'preference':'cooling','status':'UNKNOWN','evidence_refs':[],'reason':'no evidence'}]},'ranking_rationale':{'A':'commercial match only'}}
        r=await advise(req,call,plan)
        self.assertEqual(calls,['search_products','check_fulfillment_feasibility','search_manufacturer_knowledge']); self.assertEqual(r['ranking_mode'],'LLM'); self.assertFalse(r['personalization_complete']); self.assertEqual(r['top_matches'][0]['preference_assessments'][0]['status'],'UNKNOWN')
