import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from agent.recommendation_agent import advise
from agent.recommendation_runtime import (
    ApiBudget, EvaluationLimitReached, EvaluationUsage, investigation_context,
)
from agent.generalized_reasoning import interpret, obligations, run

class Refinement(unittest.IsolatedAsyncioTestCase):
    async def test_compound(self):
        async def plan(p,s):
            return {'requirements':[dict(id='R1',desired_outcome=x,requirement_type='PREFERENCE',priority='HIGH',priority_reason='explicit',attribute_codes=[],semantic_query=x) for x in ('cooling','side sleep')]}
        r=await interpret({'requirements':[{'description':'compound','priority':'HIGH','requirement_type':'PREFERENCE'}]},plan,['overall_firmness'])
        self.assertEqual([x['id'] for x in r],['R1','R2']); self.assertEqual([x['source_requirement_id'] for x in r],['R1','R1'])
    async def test_host_metadata_and_parent_identity(self):
        rows=[{'category':'TOP_MATCH','product_sku':'P','candidate':{'sku':'V','price':100,'product_id':'1'}}]
        req=[{'id':'R1','description':'cooling','requirement_type':'PREFERENCE','priority':'HIGH'}]
        state={'evidence_registry':{'ref':{'product_skus':['P']}},'preference_obligations':{}}
        async def plan(p,s):
            if s['phase']=='ASSESSMENT':
                self.assertNotIn('mandatory_satisfied',s['output_schema']['properties']['assessments']['items']['properties'])
                return {'assessments':[dict(sku='P',requirement_id='R1',knowledge_status='KNOWN',alignment='STRONG',confidence='MODERATE',reason='documented',evidence_refs=['ref'],limitations=[])]}
            self.assertNotIn('evidence_registry',s); return {'ranked_skus':['V'],'ranking_rationale':{'V':'fit'}}
        d,a,s,o=await run(plan,state,rows,req,{},[],[],[],[],[],[])
        self.assertEqual(d['ranked_skus'],['V']); self.assertEqual(a['assessments'][0]['mandatory_satisfied'],'NOT_APPLICABLE')
    async def test_api_metrics(self):
        b=ApiBudget(10**9); metrics=[]
        async def create(**kw): return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=10,completion_tokens=2,total_tokens=12))
        await b.request(create,{'model':'gpt-4o'},'ASSESSMENT',metrics)
        self.assertEqual(metrics[0]['total_tokens'],12)
    def test_context_projection(self):
        state={'candidates':[],'evidence_registry':{},'evidence':{'T1':{},'T2':{'large':'raw'}},'requirements':[],'planner_trace':['old']}
        c=investigation_context(state,[],[]); self.assertNotIn('evidence',c); self.assertNotIn('planner_trace',c)

    async def test_chat_reserves_before_provider_dispatch(self):
        usage = EvaluationUsage(chat_output=199_999)
        budget = ApiBudget(10**9, usage=usage)

        async def create(**kwargs):
            self.fail("A request outside the approved limit reached the provider")

        with self.assertRaises(EvaluationLimitReached):
            await budget.request(create, {'model':'gpt-4o'}, 'ASSESSMENT', [])
        self.assertTrue(usage.stopped)
        self.assertEqual(usage.chat_output, 199_999)

    def test_embedding_reserves_provider_retry_capacity(self):
        usage = EvaluationUsage(embedding_input=99_995)
        budget = ApiBudget(usage=usage)
        with self.assertRaises(EvaluationLimitReached):
            budget.reserve_embedding('é')
        self.assertTrue(usage.stopped)
        self.assertEqual(usage.embedding_input, 99_995)

    def test_repeated_chunk_preserves_prior_query_coverage(self):
        rows = [{'category':'TOP_MATCH', 'product_sku':'P', 'candidate':{'product_id':'1'}}]
        requirements = [
            {'id':query, 'description':query, 'attribute_codes':[], 'semantic_query':query}
            for query in ('cooling', 'stability')
        ]
        evidence = {ref:{'results':[{'chunk_id':'chunk', 'product_skus':['P']}]}
                    for ref in ('T3', 'T4')}
        trace = [
            {'ref':ref, 'status':'OK', 'tool':'search_manufacturer_knowledge',
             'arguments':{'query':query, 'product_skus':['P', 'Q']}}
            for ref, query in zip(evidence, ('cooling', 'stability'))
        ]
        results = obligations(evidence, rows, trace, requirements, {'search_manufacturer_knowledge':{}})
        self.assertEqual([r['semantic_chunk_ids'] for r in results['P']], [['chunk'], ['chunk']])
        self.assertFalse(any(r['requires_followup'] for r in results['P']))

        evidence['T3']['results'] = []
        results = obligations(evidence, rows, trace, requirements, {'search_manufacturer_knowledge':{}})
        self.assertTrue(results['P'][0]['requires_followup'])

    async def test_unknown_mandatory_evidence_does_not_complete_empty_ranking(self):
        cases = json.loads(Path('docs/baseline_requests.json').read_text())
        for case in (cases[4], cases[5]):
            with self.subTest(case=case['id']):
                req = case['request']

                async def call(name, args):
                    if name == 'search_products':
                        return {'source':'BIGCOMMERCE', 'size':req['size'], 'postal_code':req['postal_code'],
                                'candidates':[{'sku':'V', 'product_id':'1', 'product_sku':'P',
                                               'size':req['size'], 'price':'1000', 'currency':'USD'}]}
                    self.assertEqual(name, 'check_fulfillment_feasibility')
                    return {'status':'SUCCESS', 'results':[{'sku':'V', 'status':'AVAILABLE',
                            'reason_code':'REQUESTED_DATE_FEASIBLE', 'promise_source':'SIMULATED_ATP',
                            'requested_quantity':1, 'available_quantity':1,
                            'requested_delivery_date':req['delivery_date'],
                            'earliest_delivery_date':req['delivery_date']}]}

                async def plan(_, context):
                    if context['phase'] == 'INTERPRETATION':
                        return {'requirements':[
                            {**r, 'desired_outcome':r['description'], 'priority_reason':'recorded',
                             'attribute_codes':[], 'semantic_query':r['description']}
                            for r in context['requirements']
                        ]}
                    if context['phase'] == 'INVESTIGATION':
                        return {'action':'finish', 'reason':'No relevant evidence in fixture', 'unresolved_gaps':[]}
                    self.assertEqual(context['phase'], 'ASSESSMENT')
                    return {'assessments':[
                        {'sku':'V', 'requirement_id':r['id'], 'knowledge_status':'UNKNOWN',
                         'alignment':'UNKNOWN', 'confidence':'INSUFFICIENT', 'evidence_refs':[],
                         'reason':'No relevant evidence in fixture', 'limitations':['Unverified']}
                        for r in context['requirements']
                    ]}

                result = await advise(req, call, plan, generalized=True, tool_schemas={})
                self.assertEqual(result['status'], 'PARTIAL')
                self.assertEqual(result['top_matches'], [])
                self.assertEqual(result['validated_intermediate_results']['excluded_primary_skus'], ['V'])
