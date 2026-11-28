import unittest
from agent.recommendation_agent import advise
class Staged(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,fail=False):
        req={'size':'queen','postal_code':'77479','delivery_date':'2027-01-01','budget':3000,'preferences':['cooling']}
        ids=['A','B','C','D']; phases=[]
        async def call(n,a):
            if n=='search_products': return {'source':'BIGCOMMERCE','size':'queen','postal_code':'77479','candidates':[{'sku':s,'product_id':str(i),'product_sku':str(i),'size':'queen','price':str(999+i*400),'currency':'USD'} for i,s in enumerate(ids,1)]}
            if n=='check_fulfillment_feasibility': return {'status':'SUCCESS','results':[{'sku':s,'status':'AVAILABLE','reason_code':'REQUESTED_DATE_FEASIBLE','promise_source':'SIMULATED_ATP','requested_quantity':1,'available_quantity':1,'requested_delivery_date':req['delivery_date'],'earliest_delivery_date':req['delivery_date']} for s in ids]}
            raise AssertionError(n)
        async def plan(p,s):
            phase=s['phase']; phases.append(phase)
            if phase=='INVESTIGATION': return {'action':'finish','reason':'No tools','unresolved_gaps':['cooling']}
            if phase=='ASSESSMENT': return {'assessments':{k:[{'preference':'cooling','status':'UNKNOWN','reason':'No evidence','evidence_refs':[],'evidence_basis':{'construction_documented':False,'manufacturer_benefit_claim':False,'independent_performance_evidence':False,'limitations':['No source']}}] for k in ids}}
            if phase=='COMPARISON':
                self.assertEqual(len(s['required_pairs']),6)
                return {'premium_comparisons':[{**{k:v for k,v in pair.items() if k!='incremental_cost'},'preference':'cooling','premium_justification':'UNCERTAIN','incremental_benefit':'Unknown','reason':'No source','evidence_refs':[],'comparison_evidence_refs':[]} for pair in s['required_pairs']]}
            if phase=='RANKING': return {'ranked_skus':ids[::-1] if fail or not s['validation_feedback'] else ids,'ranking_rationale':{k:'Uncertain suitability' for k in ids},'alternatives':[{'sku':'invalid','comparison_sku':'A','preference':'cooling','benefit':'Unknown','evidence_refs':[]}]}
            raise AssertionError(phase)
        r=await advise(req,call,plan,tool_schemas={},comparative_enforcement=True)
        self.assertEqual(phases.count('ASSESSMENT'),1); self.assertEqual(phases.count('COMPARISON'),1)
        self.assertEqual(len(r['validated_intermediate_results']['comparisons']),6)
        return r
    async def test_stages_and_correction(self):
        r=await self.exercise(); self.assertEqual(r['ranking_mode'],'LLM'); self.assertEqual(r['stage_status']['RANKING'],'PASS'); self.assertEqual(len(r['omitted_alternatives']),1)
    async def test_preservation(self):
        r=await self.exercise(True); self.assertEqual(r['ranking_mode'],'COMMERCIAL_FALLBACK'); self.assertEqual(r['stage_status']['RANKING'],'FAILED'); self.assertEqual(len(r['validated_intermediate_results']['assessments']),4)
