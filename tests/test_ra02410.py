import unittest
from agent.generalized_reasoning import interpret, obligations, known_advantage, pairs_for, run
from evaluation.run_recommendation_suite import scenarios
class Generalized(unittest.IsolatedAsyncioTestCase):
    async def test_interpret(self):
        async def plan(p,s):
            return {'requirements':[{'id':x['id'],'desired_outcome':x['description'],'requirement_type':x['requirement_type'],'priority':x['priority'],'priority_reason':'explicit','attribute_codes':[],'semantic_query':x['description']} for x in s['requirements']]}
        for c in scenarios({}):
            r=await interpret(c['request'],plan,['overall_firmness']); self.assertEqual(len(r),len(c['request']['requirements']))
    def test_known(self):
        a={'knowledge_status':'KNOWN','alignment':'STRONG'}; b={'knowledge_status':'UNKNOWN','alignment':'UNKNOWN'}
        self.assertTrue(known_advantage(a,b)); self.assertFalse(known_advantage({**a,'alignment':'CONTRARY'},b))
    def test_coverage(self):
        rows=[{'product_sku':'A','category':'TOP_MATCH','candidate':{'sku':'A','product_id':'1'}}]; rs=[{'id':'R1','description':'one','attribute_codes':[],'semantic_query':'one'},{'id':'R2','description':'two','attribute_codes':[],'semantic_query':'two'}]
        trace=[{'ref':'T3','status':'OK','tool':'search_manufacturer_knowledge','arguments':{'product_skus':['A'],'query':'one'}}]
        o=obligations({},rows,trace,rs,{'search_manufacturer_knowledge':{}})['A']; self.assertFalse(o[0]['requires_followup']); self.assertTrue(o[1]['requires_followup'])
    def test_pairs(self):
        rows=[{'candidate':{'sku':s,'price':p}} for s,p in [('A',100),('B',100),('C',200)]]; self.assertEqual(len(pairs_for(rows)),3)
    async def test_stages(self):
        rows=[{'category':'TOP_MATCH','product_sku':s,'candidate':{'sku':s,'price':p,'product_id':s}} for s,p in [('A',100),('B',200)]]
        req=[{'id':k,'description':k,'requirement_type':'PREFERENCE','priority':'HIGH'} for k in ['R1','R2']]; idx={'refB':{'product_skus':['B']}}; state={'evidence_registry':idx,'preference_obligations':{}}
        async def plan(p,s):
            if s['phase']=='ASSESSMENT': return {'assessments':[{'sku':sku,'requirement_id':k,'knowledge_status':'KNOWN' if sku=='B' else 'UNKNOWN','alignment':'STRONG' if sku=='B' else 'UNKNOWN','confidence':'MODERATE' if sku=='B' else 'INSUFFICIENT','reason':'documented or missing','evidence_refs':['refB'] if sku=='B' else [],'limitations':['manufacturer only'],'mandatory_satisfied':'NOT_APPLICABLE'} for sku in ['A','B'] for k in ['R1','R2']]}
            if s['phase']=='COMPARISON': return {'comparisons':[{'sku':'B','comparison_sku':'A','preference_comparisons':[{'requirement_id':k,'relative_alignment':'BETTER','reason':'known positive','evidence_refs':['refB'],'comparison_evidence_refs':[]} for k in ['R1','R2']],'preferred_sku':'B','overall_reason':'documented fit','tradeoffs':['cost']}]}
            return {'ranked_skus':['B','A'],'ranking_rationale':{'A':'unknown','B':'documented'}}
        d,a,s,o=await run(plan,state,rows,req,{},[],[],[],[],[],[]); self.assertEqual(d['ranked_skus'],['B','A']); self.assertEqual(s['RANKING'],'PASS'); self.assertEqual(len(a['comparisons'][0]['preference_comparisons']),2)
