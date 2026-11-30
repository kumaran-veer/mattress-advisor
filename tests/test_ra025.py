import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from agent.evidence_registry import reference_ok, registry
from agent.recommendation_agent import advise, completion_token_limit
from agent.recommendation_runtime import (
    ApiBudget, EvaluationLimitReached, EvaluationUsage, investigation_context,
)
from agent.generalized_reasoning import comparison_order, evidence_contains_quote, featured_shortlist, interpret, obligations, run, same_blend_different_weight
from agent.verified_findings import documented_adjustable_base, documented_firmness, documented_preference_source, documented_warranty_duration

class Refinement(unittest.IsolatedAsyncioTestCase):
    def test_adjustable_base_field_requires_scoped_boolean_and_source(self):
        def record(flag, applicability="MODEL_WIDE", quote="ADJUSTABLE FRIENDLY"):
            return {"source_type": "STRUCTURED", "content": {"attributes": {
                "adjustable_base_compatible": {"status": "KNOWN", "values": [
                    {"value_boolean": flag, "applicability": applicability,
                     "evidence": [{"quote": quote}]},
                ]},
            }}}

        self.assertEqual(documented_adjustable_base({"serta": record(True)}),
                         (True, "serta", "ADJUSTABLE FRIENDLY"))
        self.assertIsNone(documented_adjustable_base({"size_only": record(True, "SIZE_SPECIFIC")}))
        self.assertIsNone(documented_adjustable_base({"unsourced": record(True, quote="")}))
        self.assertIsNone(documented_adjustable_base({"text_flag": record("true")}))
        self.assertIsNone(documented_adjustable_base({"first": record(True), "second": record(False)}))

    def test_featured_shortlist_preserves_cheaper_premium_comparators_and_unknowns(self):
        rows = [{"candidate": {"sku": sku, "price": price, "currency": "USD"},
                 "fulfillment": {"earliest_delivery_date": "2099-12-05"}}
                for sku, price in [("A", 100), ("B", 110), ("C", 120), ("D", 130), ("E", 140), ("F", 150)]]
        requirements = [{"id": "R1", "requirement_type": "PREFERENCE"}]
        findings = {(sku, "R1"): {"verified_finding": "DOCUMENTED_FIRMNESS",
                                  "knowledge_status": "KNOWN",
                                  "alignment": "STRONG" if sku in "ABC" else "WEAK"}
                    for sku in "ABCDEF"}
        findings["E", "R1"]["verified_finding"] = None
        kept, deferred = featured_shortlist(rows, requirements, findings)
        self.assertEqual({r["candidate"]["sku"] for r in kept}, set("ABCDE"))
        self.assertEqual(deferred, ["F"])
        self.assertEqual(featured_shortlist(rows[:3], requirements, findings)[1], [])

    async def test_medium_firm_neutral_comparison_keeps_verified_conflict(self):
        rows = [{"category": "TOP_MATCH", "product_sku": sku,
                 "candidate": {"sku": sku, "price": price}}
                for sku, price in [("A", 3649), ("B", 1799)]]
        records = {ref: {"source_type": "CATALOG", "product_skus": [sku],
                         "content": {"canonical": {"firmness": {"field": "Firmness", "value": value}}}}
                   for ref, sku, value in [("a1", "A", "Firm"), ("a2", "A", "Extra firm"),
                                            ("b", "B", "Medium")]}
        requirements = [{"id": "R1", "description": "Medium-firm feel", "requirement_type": "PREFERENCE",
                         "attribute_codes": ["overall_firmness"], "firmness_target": "MEDIUM_FIRM"}]

        async def plan(_, context):
            if context["phase"] == "ASSESSMENT":
                return {"assessments": [
                    {"sku": sku, "requirement_id": "R1", "knowledge_status": "KNOWN",
                     "alignment": "STRONG" if sku == "B" else "CONTRARY",
                     "confidence": "HIGH", "reason": "Documented value.",
                     "evidence_refs": [ref], "limitations": []}
                    for sku, ref in [("A", "a1"), ("B", "b")]
                ]}
            self.assertEqual(context["phase"], "COMPARISON")
            return {"comparisons": {"P1": {"preferred_sku": "A", "overall_reason": "Proposed premium.",
                     "tradeoffs": [], "preference_comparisons": {"R1": {
                         "alignment_outcome": "UNCERTAIN", "reason": "Proposed comparison.",
                     }}}}}

        result, accepted, stages, _ = await run(
            plan, {"evidence_registry": records, "preference_obligations": {}}, rows, requirements,
            {}, [], [], [], [], [], [], verify_grounding=True,
        )
        self.assertEqual(stages["RANKING"], "PASS")
        self.assertEqual(result["ranked_skus"], ["B", "A"])
        self.assertEqual(accepted["assessments"][0]["knowledge_status"], "CONFLICTING")
        self.assertFalse(accepted["verified_premiums"])
        async def assessment_only(prompt, context):
            self.assertEqual(context["phase"], "ASSESSMENT")
            return await plan(prompt, context)

        result, accepted, stages, _ = await run(
            assessment_only, {"evidence_registry": records, "preference_obligations": {}}, rows, requirements,
            {}, [], [], [], [], [], [], verify_grounding=True, optimize=True,
        )
        self.assertEqual(stages["RANKING"], "PASS")
        self.assertEqual(result["ranked_skus"], ["B", "A"])
        self.assertEqual(accepted["assessments"][1]["alignment"], "WEAK")
        self.assertEqual(accepted["comparison_scope"]["model_comparison_count"], 0)
        self.assertFalse(accepted["verified_premiums"])

    async def test_commercial_only_ranking_never_claims_preference_fit(self):
        rows = [{"category": category, "candidate": {"sku": sku, "price": price}}
                for category, sku, price in [
                    ("TOP_MATCH", "A", 1500), ("TOP_MATCH", "B", 900),
                    ("RECOMMENDED_ALTERNATIVE", "C", 1750),
                ]]
        plan = AsyncMock()
        decision, accepted, stages, _ = await run(
            plan, {"evidence_registry": {}}, rows, [], {}, [], [], [], [], [], [],
            verify_grounding=True, optimize=True,
        )
        plan.assert_not_awaited()
        self.assertEqual(decision["ranked_skus"], ["B", "A"])
        self.assertEqual(accepted["verified_premiums"], [])
        self.assertEqual(stages["RANKING"], "PASS")

    async def test_price_premium_cannot_use_known_nonmatching_firmness(self):
        rows = [{'category': 'TOP_MATCH', 'product_sku': sku,
                 'candidate': {'sku': sku, 'price': price}}
                for sku, price in [('A', 3899), ('B', 2599)]]
        req = [{'id': 'R1', 'description': 'Firm feel', 'requirement_type': 'PREFERENCE',
                'attribute_codes': ['overall_firmness'], 'firmness_target': 'FIRM'}]
        for lower_label, expected in [('Soft', 'UNCERTAIN'), ('Firm', 'WORSE')]:
            records = {sku: {'source_type': 'CATALOG', 'product_skus': [sku], 'content': {
                'canonical': {'firmness': {'field': 'Firmness', 'value': label}}}}
                for sku, label in [('A', 'Medium'), ('B', lower_label)]}

            async def plan(_, context):
                if context['phase'] == 'ASSESSMENT':
                    return {'assessments': [
                        {'sku': sku, 'requirement_id': 'R1', 'knowledge_status': 'KNOWN',
                         'alignment': 'STRONG' if label == 'Firm' else 'CONTRARY',
                         'confidence': 'HIGH', 'reason': label, 'evidence_refs': [sku], 'limitations': []}
                        for sku, label in [('A', 'Medium'), ('B', lower_label)]
                    ]}
                if context['phase'] == 'COMPARISON':
                    self.assertEqual(context['required_pairs'][0]['required_alignment']['R1'], expected)
                    return {'comparisons': {'P1': {'preferred_sku': 'A', 'overall_reason': 'A costs more.',
                        'tradeoffs': [], 'preference_comparisons': {'R1': {
                            'alignment_outcome': 'A', 'reason': 'A claims a firmness advantage.',
                        }}}}}
                self.assertEqual(context['phase'], 'COMPARISON_GROUNDING')
                self.assertFalse(context['premium_pairs'])
                return {'issues': []}

            result, accepted, stages, _ = await run(
                plan, {'evidence_registry': records, 'preference_obligations': {}},
                rows, req, {}, [], [], [], [], [], [], verify_grounding=True,
            )
            self.assertEqual(stages['RANKING'], 'PASS')
            self.assertEqual(result['ranked_skus'], ['B', 'A'])
            self.assertFalse(accepted['verified_premiums'])

    def test_comparison_review_reserves_space_for_all_required_premium_verdicts(self):
        state = {"premium_pairs": dict.fromkeys(range(12))}
        self.assertEqual(completion_token_limit("COMPARISON_GROUNDING", state, True), 4096)
        self.assertEqual(completion_token_limit("COMPARISON_GROUNDING", {}, True), 1024)
        self.assertEqual(completion_token_limit("ASSESSMENT_GROUNDING", state, True), 1024)
        self.assertEqual(completion_token_limit("COMPARISON_GROUNDING", {
            "premium_pairs": dict.fromkeys(range(40)),
        }, True), 8192)

    async def test_cycle_repair_requires_one_verified_tradeoff_at_equal_priority(self):
        rows = [{'category':'TOP_MATCH','product_sku':sku,'candidate':{'sku':sku,'price':price}}
                for sku, price in [('A',2700), ('B',2600), ('C',1300)]]
        code = 'contains_natural_materials'
        sources = {
            sku: {'source_type':'STRUCTURED','product_skus':[sku],'content':{'attributes':{
                code:{'status':'UNKNOWN','values':[]} if sku == 'C' else {
                    'status':'KNOWN','values':[{'applicability':'MODEL_WIDE','value_boolean':True,
                                               'evidence':[{'quote':'Silk blend'}]}],
                },
                'overall_firmness':{'status':'KNOWN','values':[{
                    'applicability':'MODEL_WIDE','value_code':'FIRM' if sku == 'B' else 'MEDIUM',
                    'evidence':[{'quote':'Firm' if sku == 'B' else 'Medium'}],
                }]},
            }}} for sku in 'ABC'
        }
        for firmness_priority in ('UNSPECIFIED', 'HIGH'):
            requirements = [
                dict(id='material', description='Natural materials', requirement_type='PREFERENCE',
                     attribute_codes=[code], priority='UNSPECIFIED'),
                dict(id='firmness', description='Medium feel', requirement_type='PREFERENCE',
                     attribute_codes=['overall_firmness'], priority=firmness_priority, firmness_target='MEDIUM'),
            ]

            async def plan(_, context):
                phase = context['phase']
                if phase == 'ASSESSMENT':
                    return {'assessments':[
                        dict(sku=sku, requirement_id=key,
                             knowledge_status='UNKNOWN' if sku == 'C' and key == 'material' else 'KNOWN',
                             alignment=('UNKNOWN' if sku == 'C' and key == 'material' else
                                        'CONTRARY' if sku == 'B' and key == 'firmness' else 'STRONG'),
                             confidence='HIGH', reason='Product documentation', evidence_refs=[sku], limitations=[])
                        for sku in 'ABC' for key in ('material', 'firmness')
                    ]}
                if phase == 'COMPARISON':
                    directions = [
                        ('B', 'COMPARABLE', 'A'), ('A', 'A', 'COMPARABLE'), ('C', 'B', 'C'),
                    ]
                    return {'comparisons':{
                        f'P{i}':dict(preferred_sku=winner, overall_reason='Evidence and price', tradeoffs=[],
                                    preference_comparisons={
                                        'material':dict(alignment_outcome=material, reason='Material documentation'),
                                        'firmness':dict(alignment_outcome=firmness, reason='Firmness specification'),
                                    })
                        for i,(winner,material,firmness) in enumerate(directions,1)
                    }}
                self.assertEqual(phase, 'COMPARISON_GROUNDING')
                return {'issues':[],'premium_verdicts':{'P1':dict(
                    higher_sku='A', lower_sku='C', verdict='SUPPORTED', requirement_id='material',
                    basis='DOCUMENTED_POSITIVE_VS_UNKNOWN', evidence_difference='Documented silk blend.',
                    higher_ref='A', lower_ref='C', higher_quote='Silk blend', lower_quote='',
                    higher_field='EXCERPT', lower_field='EXCERPT',
                )}}

            result, accepted, stages, _ = await run(
                plan, {'evidence_registry':sources,'preference_obligations':{}},
                rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
            )
            if firmness_priority == 'HIGH':
                self.assertEqual(stages['COMPARISON'],'FAILED')
                self.assertFalse(result)
            else:
                self.assertEqual(stages['RANKING'],'PASS')
                self.assertEqual(result['ranked_skus'], ['B','A','C'])
                self.assertEqual({(v['higher_sku'],v['lower_sku']) for v in accepted['verified_premiums']},
                                 {('A','C'),('B','C')})
                first_premium = next(p for p in accepted['comparisons'] if (p['sku'], p['comparison_sku']) == ('A','C'))
                self.assertIn('costs $1400 more', first_premium['overall_reason'])
                firmness = next(d for d in first_premium['preference_comparisons'] if d['requirement_id'] == 'firmness')
                self.assertEqual(firmness['relative_alignment'], 'COMPARABLE')

    def test_documented_facts_survive_unknown_fields_in_other_sources(self):
        records = {
            'structured': {'source_type':'STRUCTURED','content':{'attributes':{
                'overall_firmness':{'status':'UNKNOWN','values':[]},
                'edge_support_construction':{'status':'UNKNOWN','values':[]},
            }}},
            'catalog': {'source_type':'CATALOG','content':{'canonical':{
                'firmness':{'value':'Medium'},
            }}},
            'manufacturer': {'source_type':'MANUFACTURER','content':{
                'retrieval_text':'Foam encased with superior firm foam for incredible edge to edge support',
            }},
        }
        self.assertEqual(documented_firmness(records.values()), 'medium')
        self.assertEqual(documented_preference_source(records,'edge_support_construction'), 'manufacturer')
        self.assertIsNone(documented_preference_source(records,'motion_isolation_features'))
        self.assertIsNone(documented_preference_source(records,'contains_natural_materials'))

    def test_warranty_duration_requires_unambiguous_model_wide_evidence(self):
        def record(months, applicability='MODEL_WIDE'):
            return {'source_type':'STRUCTURED','content':{'attributes':{
                'warranty_duration':{'status':'KNOWN','values':[
                    {'value_number':months,'unit_code':'month','applicability':applicability,
                     'evidence':[{'quote':'10 Year Warranty'}]},
                ]},
            }}}
        records = {'a':record(120.0),'size-only':record(60,'SIZE_SPECIFIC')}
        self.assertEqual(documented_warranty_duration(records),(120,'a'))
        records['conflict'] = record(60)
        self.assertIsNone(documented_warranty_duration(records))

    async def test_findings_keep_shoulder_scope_and_model_owned_memory_foam_separate(self):
        rows = [
            {'category':'TOP_MATCH', 'product_sku':sku, 'candidate':{'sku':sku, 'price':price}}
            for sku, price in [('X1', 100), ('X2', 200)]
        ]
        registry = {
            'x1':{'source_type':'MANUFACTURER','product_skus':['X1'],
                  'content':{'retrieval_text': 'Our premier layer of advanced memory foam provides\nadditional pressure relief'}},
            'x2':{'source_type':'MANUFACTURER','product_skus':['X2'],
                  'content':{'retrieval_text':'Convoluted comfort foam'}},
            'side':{'source_type':'CATALOG','product_skus':['X2'],
                    'content':{'field':'Sleep Position (Suits)','value':'Side Sleeper'}},
        }
        requirements = [
            {'id':'R1','description':'Less shoulder pressure','requirement_type':'PREFERENCE','evidence_focus':'shoulder'},
            {'id':'R2','description':'No memory foam','requirement_type':'EXCLUSION','attribute_codes':['contains_memory_foam']},
        ]
        review_calls = []

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                return {'assessments':[
                    {'sku':sku,'requirement_id':requirement,'knowledge_status':status,
                     'alignment':alignment,'confidence':confidence,'evidence_refs':[ref],
                     'reason':'Unverified draft','limitations':[],'mandatory_quote':'','outcome_quote':quote}
                    for sku,requirement,status,alignment,confidence,ref,quote in [
                        ('X1','R1','UNKNOWN','UNKNOWN','INSUFFICIENT','x1',''),
                        ('X2','R1','KNOWN','STRONG','HIGH','side','Side Sleeper'),
                        ('X1','R2','UNKNOWN','UNKNOWN','INSUFFICIENT','x1',''),
                        ('X2','R2','UNKNOWN','UNKNOWN','INSUFFICIENT','x2',''),
                    ]
                ]}
            self.assertEqual(phase, 'ASSESSMENT_GROUNDING')
            review_calls.extend(context['proposed_output']['assessments'])
            return {'issues':[]}

        result, accepted, stages, _ = await run(
            plan, {'evidence_registry':registry,'preference_obligations':{}},
            rows, requirements, {}, [], [], [], [], [], [], verify_grounding=True,
        )
        findings = {(a['sku'],a['requirement_id']):a for a in accepted['assessments']}
        self.assertEqual(findings['X2','R1']['knowledge_status'],'UNKNOWN')
        self.assertEqual(findings['X1','R2']['mandatory_satisfied'],'NO')
        self.assertEqual(findings['X1','R2']['evidence_refs'],['x1'])
        self.assertEqual(findings['X2','R2']['mandatory_satisfied'],'UNKNOWN')
        self.assertEqual(review_calls, [])
        self.assertEqual(findings['X2','R1']['verified_finding'], 'REQUIRED_OUTCOME_UNVERIFIED')
        self.assertEqual(result['ranked_skus'],[])
        self.assertEqual(stages['ASSESSMENT'],'PASS')

    async def test_review_cannot_use_another_requirements_reference_for_the_same_sku(self):
        rows = [{'category':'TOP_MATCH','product_sku':'X2','candidate':{'sku':'V','price':100}}]
        requirements = [
            {'id':'R1','description':'Side-sleeper fit','requirement_type':'PREFERENCE'},
            {'id':'R2','description':'Shoulder pressure','requirement_type':'PREFERENCE'},
        ]
        state = {'evidence_registry':{
            'position':{'source_type':'CATALOG','product_skus':['X2'],'content':'Side Sleeper'},
            'construction':{'source_type':'MANUFACTURER','product_skus':['X2'],'content':'Lumbar zoning'},
        },'preference_obligations':{}}
        prior_error = []

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                prior_error.extend(context['validation_feedback'])
                return {'assessments':[
                    {'sku':'V','requirement_id':k,'knowledge_status':'KNOWN' if known else 'UNKNOWN',
                     'alignment':'STRONG' if known else 'UNKNOWN','confidence':'HIGH' if known else 'INSUFFICIENT',
                     'reason':'Side sleeper is listed.' if known else 'Shoulder relief is unverified.',
                     'evidence_refs':[ref],'limitations':[]}
                    for k,known,ref in [('R1',True,'position'),('R2',False,'construction')]
                ]}
            if phase == 'ASSESSMENT_GROUNDING' and not prior_error:
                self.assertIn('requirement_id', context['output_schema']['properties']['issues']['items']['required'])
                return {'issues':[{'sku':'V','requirement_id':'R2','category':'INCORRECT_FACT',
                                    'claim':'Shoulder relief is unverified.','issue':'Side Sleeper proves relief.',
                                    'source_ref':'position','source_quote':'Side Sleeper'}]}
            if phase == 'RANKING':
                return {'ranking_rationale':{'V':'Side-sleeper fit is documented. Shoulder relief is unverified.'}}
            return {'issues':[]}

        _, accepted, status, _ = await run(
            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
        )
        self.assertIn('no valid product-scoped contradiction', prior_error[0])
        self.assertEqual(accepted['assessments'][1]['knowledge_status'], 'UNKNOWN')
        self.assertEqual(status['RANKING'], 'PASS')

    async def test_catalog_temperature_labels_do_not_prove_cooling_or_absence(self):
        rows = [{'category':'TOP_MATCH','product_sku':'P','candidate':{'sku':'V','price':100}}]
        requirements = [{'id':'R1','description':'Less heat at night','requirement_type':'PREFERENCE',
                         'attribute_codes':['cooling_construction_features']}]
        state = {'evidence_registry':{'catalog':{
            'source_type':'CATALOG','product_skus':['P'],'content':{
                'canonical':{'cooling':{'value':'No','field':'Cooling'}},
                'additional_attributes':{'Temperature Regulating':{'value':'Yes','field':'Temperature Regulating'}},
            },
        }},'preference_obligations':{}}

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                return {'assessments':[{'sku':'V','requirement_id':'R1','knowledge_status':'KNOWN',
                        'alignment':'CONTRARY','confidence':'HIGH','reason':'No cooling features',
                        'evidence_refs':['catalog'],'limitations':[]}]}
            self.fail(f'Unexpected model phase: {phase}')

        result, accepted, stages, _ = await run(
            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
        )
        assessment = accepted['assessments'][0]
        self.assertEqual(assessment['verified_finding'],'CATALOG_TEMPERATURE_DISTINCTION')
        self.assertEqual(assessment['alignment'],'UNKNOWN')
        self.assertIn('Temperature Regulating: Yes',assessment['reason'])
        self.assertEqual(result['ranking_rationale']['V'], assessment['reason'])
        self.assertEqual(stages['RANKING'],'PASS')

    async def test_cooling_design_does_not_verify_experienced_heat_reduction(self):
        rows = [{'category':'TOP_MATCH','product_sku':'P','candidate':{'sku':'V','price':100}}]
        requirements = [{'id':'R1','description':'Less heat at night','requirement_type':'PREFERENCE',
                         'attribute_codes':[],'cooling_outcome':True}]
        state = {'evidence_registry':{'design':{
            'source_type':'MANUFACTURER','product_skus':['P'],'content':{
                'retrieval_text':'Cooling Cover and graphite technology pulling heat away from the sleeping surface.',
            },
        }},'preference_obligations':{}}
        phases = []

        async def plan(_, context):
            phases.append(context['phase'])
            self.assertEqual(context['phase'],'ASSESSMENT')
            return {'assessments':[{'sku':'V','requirement_id':'R1','knowledge_status':'KNOWN',
                    'alignment':'STRONG','confidence':'HIGH','reason':'This mattress reduces heat retention.',
                    'evidence_refs':['design'],'limitations':[],'cooling_performance_quote':''}]}

        result, accepted, stages, _ = await run(
            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
        )
        self.assertEqual(phases,['ASSESSMENT'])
        self.assertEqual(stages['RANKING'],'PASS')
        finding = accepted['assessments'][0]
        self.assertEqual(finding['knowledge_status'],'UNKNOWN')
        self.assertEqual(finding['evidence_refs'],['design'])
        self.assertIn('Measured heat reduction remains unverified.',result['ranking_rationale']['V'])

    async def test_unlisted_side_suitability_stays_unknown_through_ranking(self):
        rows = [{'category':'TOP_MATCH','product_sku':'X1','candidate':{'sku':'V','price':100}}]
        requirements = [{'id':'R1','description':'Fits side sleeping','requirement_type':'PREFERENCE',
                         'sleep_position':'SIDE'}]
        state = {'evidence_registry':{'catalog':{
            'source_type':'CATALOG','product_skus':['X1'],'content':{
                'additional_attributes':{'Sleep Position (Suits)':{
                    'value':'Back or Stomach Sleeper','field':'Sleep Position (Suits)',
                }},
            },
        }},'preference_obligations':{}}

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                return {'assessments':[{'sku':'V','requirement_id':'R1','knowledge_status':'KNOWN',
                        'alignment':'CONTRARY','confidence':'HIGH','reason':'Unsuitable for side sleepers',
                        'evidence_refs':['catalog'],'limitations':[]}]}
            self.fail(f'Unexpected model phase: {phase}')

        result, _, stages, _ = await run(
            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
        )
        self.assertEqual(stages['RANKING'],'PASS')
        self.assertNotIn('Unsuitable',result['ranking_rationale']['V'])
        self.assertIn('I couldn’t verify whether it’s suitable for side sleeping.',result['ranking_rationale']['V'])

    async def test_unresolved_sleep_position_without_catalog_listing_uses_verified_scope(self):
        rows = [{'category':'TOP_MATCH','product_sku':'X','candidate':{'sku':'V','price':100}}]
        requirements = [{'id':'R1','description':'Fits side sleeping','requirement_type':'PREFERENCE',
                         'sleep_position':'SIDE'}]
        state = {'evidence_registry':{'catalog':{
            'source_type':'CATALOG','product_skus':['X'],'content':{'additional_attributes':{}},
        }},'preference_obligations':{}}
        for reported_status in ('UNKNOWN', 'NOT_INVESTIGATED', 'KNOWN'):
            with self.subTest(status=reported_status):
                reviewed = []

                async def plan(_, context):
                    if context['phase'] == 'ASSESSMENT':
                        return {'assessments':[dict(sku='V', requirement_id='R1',
                            knowledge_status=reported_status, alignment='CONTRARY' if reported_status == 'KNOWN' else 'UNKNOWN',
                            confidence='HIGH', reason='This mattress is unsuitable for side sleepers.',
                            evidence_refs=['catalog'], limitations=[])]}
                    reviewed.append(context['phase'])
                    return {'issues':[dict(sku='V', requirement_id='R1', category='SOURCE_SCOPE',
                        claim='This mattress is unsuitable for side sleepers.',
                        issue='The catalog does not establish this.', source_ref='', source_quote='')]}

                result, accepted, stages, _ = await run(
                    plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
                )
                if reported_status == 'KNOWN':
                    self.assertEqual(stages['ASSESSMENT'], 'FAILED')
                    self.assertIn('ASSESSMENT_GROUNDING', reviewed)
                else:
                    self.assertEqual(stages['RANKING'], 'PASS')
                    self.assertEqual(reviewed, [])
                    finding = accepted['assessments'][0]
                    self.assertEqual(finding['knowledge_status'], reported_status)
                    self.assertEqual(finding['alignment'], 'UNKNOWN')
                    self.assertEqual(finding['evidence_refs'], ['catalog'])
                    self.assertIn('I couldn’t verify whether it’s suitable for side sleeping.', result['ranking_rationale']['V'])
                    self.assertNotIn('unsuitable', result['ranking_rationale']['V'])

    async def test_other_positions_are_valid_context_for_unknown_side_sleep_premium(self):
        rows = [{'category':'TOP_MATCH','product_sku':sku,'candidate':{'sku':sku,'price':price}}
                for sku,price in [('X2',2799),('X1',2599)]]
        field = 'Sleep Position (Suits)'
        registry = {
            sku: {'source_type':'CATALOG','product_skus':[sku],'content':{
                'additional_attributes':{field:{'field':field,'value':label}},
            }}
            for sku,label in [('X2','Side Sleeper'),('X1','Back or Stomach Sleeper')]
        }
        state = {'evidence_registry':registry,'preference_obligations':{}}
        requirements = [{'id':'R1','description':'Side sleeping','requirement_type':'PREFERENCE',
                         'sleep_position':'SIDE'}]

        for lower_quote, cited_ref, should_pass in [
            ('Sleep Position (Suits): Back or Stomach Sleeper', None, True),
            ('Back or Stomach Sleeper', None, True),
            ('Sleep Position (Suits): Side Sleeper', None, False),
            ('Not suitable for side sleepers', None, False),
            ('', 'X1', True),
            ('', 'other', False),
        ]:
            with self.subTest(lower_quote=lower_quote, cited_ref=cited_ref):
                if cited_ref is not None:
                    registry['X1']['content']['additional_attributes'][field] = None
                    registry['other'] = {'source_type':'CATALOG','product_skus':['OTHER'],
                                         'content':{'additional_attributes':{field:None}}}

                async def plan(_, context):
                    if context['phase'] == 'ASSESSMENT':
                        return {'assessments':[
                            {'sku':sku,'requirement_id':'R1',
                             'knowledge_status':'UNKNOWN' if sku == 'X1' and cited_ref else 'KNOWN',
                             'alignment':'UNKNOWN' if sku == 'X1' and cited_ref else 'STRONG',
                             'confidence':'HIGH','reason':'Draft','evidence_refs':[sku],'limitations':[]}
                            for sku in ('X2','X1')
                        ]}
                    if context['phase'] == 'COMPARISON':
                        return {'comparisons': {'P1': {'preferred_sku':'X2','overall_reason':'Documented side-sleep fit',
                            'tradeoffs':[],'preference_comparisons':{'R1':{
                                'alignment_outcome':'X2','reason':'The other listing leaves side sleep unverified.',
                            }},
                        }}}
                    self.assertEqual(context['phase'],'COMPARISON_GROUNDING')
                    return {'issues':[],'premium_verdicts':{'P1':{
                        'verdict':'SUPPORTED','requirement_id':'R1','basis':'DOCUMENTED_POSITIVE_VS_UNKNOWN',
                        'evidence_difference':'Only X2 documents side-sleeper fit.',
                        'higher_quote':'Sleep Position (Suits): Side Sleeper','lower_quote':lower_quote,
                        **({'higher_ref':'X2','higher_field':'SLEEP_POSITION',
                            'lower_ref':cited_ref,'lower_field':'SLEEP_POSITION'} if cited_ref else {}),
                    }}}

                result, accepted, stages, _ = await run(
                    plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
                )
                lower = next(a for a in accepted['assessments'] if a['sku']=='X1')
                self.assertEqual(lower['knowledge_status'],'UNKNOWN')
                if should_pass:
                    self.assertEqual(stages['RANKING'],'PASS')
                    self.assertEqual(result['ranked_skus'],['X2','X1'])
                    self.assertEqual(accepted['verified_premiums'][0]['lower_quote'],lower_quote)
                    if cited_ref:
                        self.assertEqual(accepted['verified_premiums'][0]['lower_context_ref'],'X1')
                        self.assertEqual(accepted['verified_premiums'][0]['lower_refs'],[])
                else:
                    self.assertEqual(stages['COMPARISON'],'FAILED')
                    self.assertFalse(result)

    async def test_verified_firmness_difference_corrects_mislabeled_premium_basis(self):
        rows = [{'category':'TOP_MATCH','product_sku':sku,'candidate':{'sku':sku,'price':price}}
                for sku,price in [('A',2599),('B',1399)]]
        entries = {
            'firm':{'source_type':'CATALOG','product_skus':['A'],'content':{
                'canonical':{'firmness':{'field':'Firmness','value':'Firm'}},
            }},
            'medium':{'source_type':'STRUCTURED','product_skus':['B'],'content':{
                'attributes':{'overall_firmness':{'status':'KNOWN','values':[
                    {'value_code':'MEDIUM','applicability':'MODEL_WIDE','evidence':[{'quote':'Medium'}]},
                ]}},
            }},
        }
        state = {'evidence_registry':entries,'preference_obligations':{}}
        requirements = [{'id':'R1','description':'Firm sleeping surface','requirement_type':'PREFERENCE',
                         'attribute_codes':['overall_firmness']}]
        unknown = 'DOCUMENTED_POSITIVE_VS_UNKNOWN'
        direct = 'DIRECT_CUSTOMER_FIT'
        for lower_alignment, quote, basis, should_pass in [
            ('CONTRARY','Medium',unknown,True), ('WEAK','Medium',unknown,True),
            ('CONTRARY','Firmness: Medium',direct,True),
            ('WEAK','Firmness: Medium',unknown,True),
            ('WEAK','Firmness: Firm',direct,False),
            ('WEAK','Cooling: Medium',direct,False),
            ('WEAK','Firm',unknown,False), ('CONTRARY','Soft',unknown,False),
            ('WEAK','',unknown,False), ('STRONG','Medium',unknown,False),
        ]:
            with self.subTest(lower_alignment=lower_alignment, quote=quote, basis=basis):
                async def plan(_, context):
                    if context['phase'] == 'ASSESSMENT':
                        return {'assessments':[
                            {'sku':sku,'requirement_id':'R1','knowledge_status':'KNOWN','alignment':align,
                             'confidence':'HIGH','reason':ref,'evidence_refs':[ref],'limitations':[]}
                            for sku,align,ref in [('A','STRONG','firm'),('B',lower_alignment,'medium')]
                        ]}
                    if context['phase'] == 'COMPARISON':
                        return {'comparisons':{'P1':{'preferred_sku':'A','overall_reason':'Firm is the requested fit.',
                                'tradeoffs':[],'preference_comparisons':{'R1':{
                                    'alignment_outcome':'A','reason':'Firm matches more closely.',
                                }}}}}
                    if context['phase'] == 'COMPARISON_GROUNDING':
                        return {'issues':[],'premium_verdicts':{'P1':{
                            'verdict':'SUPPORTED','requirement_id':'R1','basis':basis,
                            'evidence_difference':'Firm fits; medium differs.',
                            'higher_quote':'Firmness: Firm','lower_quote':quote,
                        }}}
                    if context['phase'] == 'RANKING':
                        return {'ranking_rationale':{'A':'Documented firm feel at a higher price.',
                                                     'B':'Documented medium feel at a lower price.'}}
                    return {'issues':[]}

                result, accepted, stages, _ = await run(
                    plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
                )
                self.assertEqual(accepted['assessments'][1]['knowledge_status'],'KNOWN')
                self.assertEqual(accepted['assessments'][1]['alignment'],lower_alignment)
                if should_pass:
                    self.assertEqual(stages['RANKING'],'PASS')
                    self.assertEqual(accepted['verified_premiums'][0]['basis'],'DIRECT_CUSTOMER_FIT')
                    self.assertEqual(result['ranked_skus'],['A','B'])
                    self.assertIn('firm feel, which matches your preference', result['ranking_rationale']['A'])
                    if lower_alignment == 'WEAK':
                        self.assertIn('medium feel, which only partly matches what you prefer', result['ranking_rationale']['B'])
                else:
                    self.assertEqual(stages['COMPARISON'],'FAILED')
                    self.assertFalse(result)

    async def test_firmness_field_binding_is_stable_across_wording_and_fit_variants(self):
        rows = [{'category':'TOP_MATCH','product_sku':sku,'candidate':{'sku':sku,'price':price}}
                for sku,price in [('A',2599),('B',1399)]]
        records = {
            'firm':{'source_type':'CATALOG','product_skus':['A'],'content':{
                'canonical':{'firmness':{'field':'Firmness','value':'Firm'}},
            }},
            'medium':{'source_type':'STRUCTURED','product_skus':['B'],'content':{
                'attributes':{'overall_firmness':{'status':'KNOWN','values':[
                    {'value_code':'MEDIUM','applicability':'MODEL_WIDE','evidence':[{'quote':'Medium'}]},
                ]}},
            }},
            'other-product':{'source_type':'CATALOG','product_skus':['C'],'content':{
                'canonical':{'firmness':{'field':'Firmness','value':'Medium'}},
            }},
        }
        requirements = [{'id':'R1','description':'Firm sleeping surface','requirement_type':'PREFERENCE',
                         'attribute_codes':['overall_firmness'],'firmness_target':'FIRM'}]
        variants = [
            ('medium', 'Medium', 'EXCERPT', True),
            ('medium', 'Firmness: Medium', 'EXCERPT', True),
            ('medium', 'FIRMNESS:  MEDIUM', 'OVERALL_FIRMNESS', True),
            ('medium', '', 'OVERALL_FIRMNESS', True),
            ('other-product', 'Medium', 'EXCERPT', False),
            ('firm', 'Medium', 'OVERALL_FIRMNESS', False),
            ('medium', 'Cooling: Medium', 'OVERALL_FIRMNESS', False),
            ('medium', '', 'EXCERPT', False),
        ]
        for reversed_order in (False, True):
            items = list(records.items())
            state = {'evidence_registry':dict(reversed(items) if reversed_order else items),
                     'preference_obligations':{}}
            for alignment in ('WEAK','CONTRARY','MODERATE'):
                for lower_ref, quote, field, valid in variants:
                    with self.subTest(reversed_order=reversed_order, alignment=alignment, ref=lower_ref, quote=quote):
                        async def plan(_, context):
                            phase = context['phase']
                            if phase == 'ASSESSMENT':
                                return {'assessments':[
                                    {'sku':sku, 'requirement_id':'R1','knowledge_status':'KNOWN',
                                     'alignment':fit,'confidence':'HIGH','reason':ref,
                                     'evidence_refs':[ref],'limitations':[]}
                                    for sku,fit,ref in [('A','STRONG','firm'),('B',alignment,'medium')]
                                ]}
                            if phase == 'COMPARISON':
                                return {'comparisons':{'P1':{'preferred_sku':'A',
                                    'overall_reason':'A documents firm feel.', 'tradeoffs':[],
                                    'preference_comparisons':{'R1':{
                                        'alignment_outcome':'A','reason':'Firm matches the preference.',
                                    }}}}}
                            if phase == 'COMPARISON_GROUNDING':
                                fields = context['output_schema']['properties']['premium_verdicts']['properties']['P1']['properties']
                                self.assertEqual(fields['higher_ref']['enum'], ['firm'])
                                self.assertEqual(fields['lower_ref']['enum'], ['medium'])
                                self.assertEqual(fields['lower_field']['enum'], ['OVERALL_FIRMNESS'])
                                self.assertEqual(fields['lower_quote']['enum'], [''])
                                return {'issues':[],'premium_verdicts':{'P1':{
                                    'verdict':'SUPPORTED','requirement_id':'R1',
                                    'basis':'DOCUMENTED_POSITIVE_VS_UNKNOWN',
                                    'evidence_difference':'Firm matches the preference.',
                                    'higher_ref':'firm','higher_field':'OVERALL_FIRMNESS','higher_quote':'',
                                    'lower_ref':lower_ref,'lower_field':field,'lower_quote':quote,
                                }}}
                            self.assertEqual(phase,'ASSESSMENT_GROUNDING')
                            return {'issues':[]}

                        result, accepted, stages, _ = await run(
                            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
                        )
                        if valid:
                            self.assertEqual(stages['RANKING'],'PASS')
                            self.assertEqual(result['ranked_skus'],['A','B'])
                            premium = accepted['verified_premiums'][0]
                            self.assertEqual(premium['basis'],'DIRECT_CUSTOMER_FIT')
                            self.assertEqual(premium['higher_refs'],['firm'])
                            self.assertEqual(premium['lower_refs'],['medium'])
                        else:
                            self.assertEqual(stages['COMPARISON'],'FAILED')
                            self.assertFalse(result)

    async def test_material_ranking_uses_verified_premium_instead_of_new_prose(self):
        rows = [{'category':'TOP_MATCH','product_sku':sku,'candidate':{'sku':sku,'price':price}}
                for sku,price in [('A',200),('B',100)]]
        requirements = [{'id':'R1','description':'Natural materials','requirement_type':'PREFERENCE',
                         'attribute_codes':['contains_natural_materials']}]
        state = {'evidence_registry':{'blend':{'source_type':'MANUFACTURER','product_skus':['A'],
                 'content':{'retrieval_text':'22oz SILK & HOLLO FIBRE'}}},'preference_obligations':{}}

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                return {'assessments':[
                    {'sku':'A','requirement_id':'R1','knowledge_status':'KNOWN','alignment':'STRONG',
                     'confidence':'HIGH','reason':'Silk is documented.','evidence_refs':['blend'],'limitations':[]},
                    {'sku':'B','requirement_id':'R1','knowledge_status':'UNKNOWN','alignment':'UNKNOWN',
                     'confidence':'INSUFFICIENT','reason':'Composition unverified.','evidence_refs':[],'limitations':[]},
                ]}
            if phase == 'COMPARISON':
                return {'comparisons':{'P1':{
                    'preference_comparisons':{'R1':{'alignment_outcome':'A','reason':'Silk is documented for A.'}},
                    'preferred_sku':'A','overall_reason':'A has documentation of silk.','tradeoffs':[],
                }}}
            if phase == 'COMPARISON_GROUNDING':
                return {'issues':[],'premium_verdicts':{'P1':{'verdict':'SUPPORTED',
                    'evidence_difference':'Only A documents silk.','requirement_id':'R1',
                    'basis':'DOCUMENTED_POSITIVE_VS_UNKNOWN','higher_quote':'22oz SILK & HOLLO FIBRE','lower_quote':''}}}
            self.assertEqual(phase,'ASSESSMENT_GROUNDING')
            return {'issues':[]}

        result, accepted, stages, _ = await run(
            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
        )
        self.assertEqual(stages['RANKING'],'PASS')
        self.assertEqual(accepted['verified_premiums'][0]['requirement_id'],'R1')
        reason = result['ranking_rationale']['A']
        self.assertIn('their quantity is unverified', reason)
        self.assertIn('$100 more', reason)
        self.assertIn('The verified advantage is for documented natural materials.', reason)
        self.assertNotIn('this preference', reason)
        self.assertNotIn('22oz', reason)

    async def test_unknown_material_context_requires_matching_product_and_field(self):
        # Expected knowledge comes from the structured records, independently of the verdict.
        expected = {'02542M':'KNOWN', '2':'UNKNOWN'}
        material_code = 'contains_natural_materials'
        quote = '22oz SILK & HOLLO FIBRE'
        records = {
            'T3:02542M':{'source_type':'STRUCTURED','product_skus':['02542M'],'content':{
                'attributes':{material_code:{'status':'KNOWN','values':[
                    {'value_boolean':True,'applicability':'MODEL_WIDE','evidence':[{'quote':quote}]},
                ]}},
            }},
            'T3:2':{'source_type':'STRUCTURED','product_skus':['2'],'content':{
                'attributes':{material_code:{'status':'UNKNOWN','values':[]}},
            }},
            'T3:1':{'source_type':'STRUCTURED','product_skus':['1'],'content':{
                'attributes':{material_code:{'status':'UNKNOWN','values':[]}},
            }},
            'unrelated':{'source_type':'STRUCTURED','product_skus':['2'],'content':{
                'attributes':{'warranty_duration':{'status':'UNKNOWN','values':[]}},
            }},
            'conflict':{'source_type':'STRUCTURED','product_skus':['2'],'content':{
                'attributes':{material_code:{'status':'KNOWN','values':[{'value_boolean':True}]}},
            }},
        }
        rows = [{'category':'TOP_MATCH','product_sku':sku,'candidate':{'sku':sku,'price':price}}
                for sku,price in [('02542M',2799),('2',1399)]]
        requirements = [{'id':'R1','description':'Documented natural materials',
                         'requirement_type':'PREFERENCE','attribute_codes':[material_code]}]
        for lower_ref, higher_quote, conflict, lower_sku, valid in [
            ('T3:2',quote,False,'2',True), ('',quote,False,'2',True),
            ('T3:1',quote,False,'2',False), ('unrelated',quote,False,'2',False),
            ('T3:2','',False,'2',False), ('T3:2',quote,True,'2',False),
            ('T3:2',quote,False,'1',False),
        ]:
            with self.subTest(lower_ref=lower_ref, higher_quote=higher_quote, conflict=conflict):
                sources = {k:v for k,v in records.items() if conflict or k!='conflict'}

                async def plan(_, context):
                    phase = context['phase']
                    if phase == 'ASSESSMENT':
                        return {'assessments':[
                            {'sku':sku,'requirement_id':'R1','knowledge_status':status,
                             'alignment':'STRONG' if status=='KNOWN' else 'UNKNOWN',
                             'confidence':'HIGH' if status=='KNOWN' else 'INSUFFICIENT',
                             'reason':'Silk is documented.' if status=='KNOWN' else 'Composition is unresolved.',
                             'evidence_refs':[f'T3:{sku}'] + (['unrelated'] if sku=='2' else []),
                             'limitations':[]} for sku,status in expected.items()
                        ]}
                    if phase == 'COMPARISON':
                        return {'comparisons':{'P1':{
                            'preferred_sku':'02542M','overall_reason':'Silk is documented for 02542M.',
                            'tradeoffs':[],'preference_comparisons':{'R1':{
                                'alignment_outcome':'02542M','reason':'Only 02542M documents silk.',
                            }},
                        }}}
                    if phase == 'COMPARISON_GROUNDING':
                        schema = context['output_schema']['properties']['premium_verdicts']['properties']['P1']['properties']
                        self.assertEqual(schema['higher_sku']['enum'], ['02542M'])
                        self.assertEqual(schema['lower_sku']['enum'], ['2'])
                        self.assertNotIn('T3:1', schema['lower_ref']['enum'])
                        self.assertEqual(schema['lower_field']['enum'], ['EXCERPT'])
                        return {'issues':[],'premium_verdicts':{'P1':{
                            'higher_sku':'02542M','lower_sku':lower_sku,
                            'verdict':'SUPPORTED','requirement_id':'R1','basis':'DOCUMENTED_POSITIVE_VS_UNKNOWN',
                            'evidence_difference':'Only 02542M has documented silk.',
                            'higher_ref':'T3:02542M','higher_field':'EXCERPT','higher_quote':higher_quote,
                            'lower_ref':lower_ref,'lower_field':'EXCERPT','lower_quote':'',
                        }}}
                    self.assertEqual(phase,'ASSESSMENT_GROUNDING')
                    return {'issues':[]}

                result, accepted, stages, _ = await run(
                    plan,{'evidence_registry':sources,'preference_obligations':{}},
                    rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
                )
                self.assertEqual({a['sku']:a['knowledge_status'] for a in accepted['assessments']},expected)
                if valid:
                    self.assertEqual(stages['RANKING'],'PASS')
                    premium = accepted['verified_premiums'][0]
                    self.assertEqual(premium.get('lower_context_ref'), lower_ref or None)
                    self.assertEqual(premium['lower_refs'],[])
                    self.assertIn('quantity is unverified',result['ranking_rationale']['02542M'])
                else:
                    self.assertEqual(stages['COMPARISON'],'FAILED')
                    self.assertFalse(result)

    def test_pdf_quote_accepts_added_sentence_period_without_allowing_paraphrase(self):
        source = {"retrieval_text": "Our premier layer of advanced memory foam provides\nadditional pressure relief\n"}
        self.assertTrue(evidence_contains_quote(
            source, "Our premier layer of advanced memory foam provides additional pressure relief."
        ))
        self.assertFalse(evidence_contains_quote(source, "This mattress contains no memory foam."))
        self.assertFalse(evidence_contains_quote({"retrieval_text": "Convoluted comfort foam"},
                                                "advanced memory foam."))
        self.assertFalse(evidence_contains_quote(source, "."))

    def test_weight_difference_in_shared_blend_does_not_measure_a_constituent(self):
        self.assertTrue(same_blend_different_weight("22oz SILK & HOLLO FIBRE", "10 oz silk & hollo fibre"))
        self.assertTrue(same_blend_different_weight("450 g wool and cotton", "200 g wool and cotton"))
        self.assertFalse(same_blend_different_weight("450 g certified wool", "200 g certified wool"))
        self.assertFalse(same_blend_different_weight("Firm", "Medium"))
        self.assertFalse(same_blend_different_weight("22 oz silk and cotton", "10 oz silk and foam"))

    def test_ranking_order_keeps_validated_premium_and_rejects_cycle(self):
        comparisons = [
            {'sku':'A', 'comparison_sku':'B', 'preferred_sku':'A', 'incremental_cost':'200'},
            {'sku':'A', 'comparison_sku':'C', 'preferred_sku':'A', 'incremental_cost':'400'},
            {'sku':'B', 'comparison_sku':'C', 'preferred_sku':'UNCERTAIN', 'incremental_cost':'200'},
        ]
        self.assertEqual(comparison_order({'A','B','C'}, comparisons), ['A','C','B'])
        comparisons[1]['preferred_sku'] = 'C'
        comparisons[2]['preferred_sku'] = 'B'
        self.assertIsNone(comparison_order({'A','B','C'}, comparisons))

    def test_catalog_evidence_keeps_field_and_value_in_same_record(self):
        x2 = {'additional_attributes': {
            'Sleep Position (Suits)': {'field':'Sleep Position (Suits)', 'value':'Side Sleeper'},
            'Firmness': {'field':'Firmness', 'value':'Medium'},
        }}
        x1 = {'additional_attributes': {
            'Sleep Position (Suits)': {'field':'Sleep Position (Suits)', 'value':'Back or Stomach Sleeper'},
        }}
        quote = '"Sleep Position (Suits)": "Side Sleeper"'
        self.assertTrue(evidence_contains_quote(x2, quote))
        self.assertFalse(evidence_contains_quote(x1, quote))
        self.assertFalse(evidence_contains_quote(x2, 'Firmness: Side Sleeper'))
        self.assertFalse(evidence_contains_quote(x2, 'Sleep Position (Suits): Side'))
        self.assertFalse(evidence_contains_quote(x2, ''))

    def test_reduced_dollar_cap_blocks_reservation_before_token_limits(self):
        usage = EvaluationUsage(max_cost_usd=3.80)
        usage.reserve(chat_input=800_000, chat_output=179_999)
        with self.assertRaises(EvaluationLimitReached):
            usage.reserve(chat_output=2)
        self.assertEqual(usage.chat_output, 179_999)
        self.assertTrue(usage.stopped)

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

    async def test_retries_transient_server_error_inside_usage_budget(self):
        class TransientError(Exception):
            status_code = 503

        usage = EvaluationUsage()
        budget = ApiBudget(10**9, usage=usage)
        metrics = []
        response = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=20, completion_tokens=2, total_tokens=22))
        create = AsyncMock(side_effect=[TransientError(), response])
        with patch('agent.recommendation_runtime.asyncio.sleep', new_callable=AsyncMock):
            await budget.request(create, {'model':'gpt-4o', 'max_completion_tokens':10}, 'ASSESSMENT', metrics)
        self.assertEqual([m['status'] for m in metrics], ['ERROR', 'OK'])
        self.assertGreater(usage.chat_input, 20)
        self.assertEqual(usage.chat_output, 12)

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

    def test_catalog_reference_cannot_cite_another_product(self):
        rows = [
            {'product_sku':sku, 'candidate':{'product_id':product_id}}
            for sku, product_id in [('A', '1'), ('B', '2')]
        ]
        evidence = {'T1':{'1':{'firmness':'Firm'}, '2':{'firmness':'Medium'}}}
        index = registry(evidence, rows, scoped_catalog=True)
        self.assertEqual(index['T1:A']['content'], {'firmness':'Firm'})
        self.assertEqual(index['T1:B']['content'], {'firmness':'Medium'})
        self.assertTrue(reference_ok('T1:A', rows[0], evidence, index))
        self.assertFalse(reference_ok('T1:B', rows[0], evidence, index))

    async def test_comparison_attaches_validated_side_references_and_checks_rationale(self):
        rows = [
            {'category':'TOP_MATCH', 'product_sku':sku, 'candidate':{'sku':sku, 'price':price}}
            for sku, price in [('A', 200), ('B', 100)]
        ]
        requirements = [{'id':'R1', 'description':'firmness', 'requirement_type':'PREFERENCE'}]
        state = {'evidence_registry':{'ref-B':{'product_skus':['B']}}, 'preference_obligations':{}}
        ranking_attempts = []

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                return {'assessments':[
                    {'sku':sku, 'requirement_id':'R1', 'knowledge_status':knowledge,
                     'alignment':alignment, 'confidence':confidence, 'evidence_refs':refs,
                     'reason':'Evidence status', 'limitations':['Manufacturer documentation']}
                    for sku, knowledge, alignment, confidence, refs in [
                        ('A', 'UNKNOWN', 'UNKNOWN', 'INSUFFICIENT', []),
                        ('B', 'KNOWN', 'STRONG', 'MODERATE', ['ref-B']),
                    ]
                ]}
            if phase == 'COMPARISON':
                self.assertEqual(context['required_pairs'][0]['required_alignment'], {'R1':'WORSE'})
                definition = context['output_schema']['properties']['comparisons']['properties']['P1']
                direction = definition['properties']['preference_comparisons']['properties']['R1']
                self.assertEqual(direction['properties']['alignment_outcome']['enum'], ['B'])
                feedback = context['validation_feedback']
                if feedback:
                    self.assertTrue(any('A has no known support' in error for error in feedback))
                return {'comparisons':{'P1':{'preferred_sku':'B',
                        'overall_reason':'Only B has documented alignment', 'tradeoffs':[],
                        'preference_comparisons':{'R1':{'alignment_outcome':'B' if feedback else 'A',
                                                       'reason':'Only B has documented firmness'}}}}}
            self.assertEqual(context['top_match_skus'], ['B','A'])
            ranking_attempts.append(context['validation_feedback'])
            rationale = [
                'Equivalent performance',
                'This mattress provides more natural materials and edge support.',
                'Documented firmness at a lower price',
            ][len(ranking_attempts) - 1]
            if len(ranking_attempts) == 3:
                self.assertNotIn('B', context['previous_response']['ranking_rationale'])
            return {'ranking_rationale':{'B':rationale,'A':'Firmness unknown'}}

        result, stages, status, _ = await run(plan, state, rows, requirements, {}, [], [], [], [], [], [])
        self.assertEqual(result['ranked_skus'], ['B','A'])
        comparison = stages['comparisons'][0]['preference_comparisons'][0]
        self.assertEqual(comparison['evidence_refs'], [])
        self.assertEqual(comparison['comparison_evidence_refs'], ['ref-B'])
        self.assertIn('comparative performance', ranking_attempts[1][0])
        self.assertIn('unverified natural-material quantity', ranking_attempts[2][0])
        self.assertEqual(status['RANKING'], 'PASS')

    async def test_grounding_review_correction_precedes_publication(self):
        rows = [{'category':'TOP_MATCH', 'product_sku':'P', 'candidate':{'sku':'V', 'price':100}}]
        requirements = [{'id':'R1', 'description':'Cooling', 'requirement_type':'PREFERENCE'}]
        state = {'evidence_registry':{
            'ref':{'product_skus':['P'], 'source_type':'MANUFACTURER', 'content':{'retrieval_text':'Mesh cover'}},
            'outside':{'product_skus':['Q']},
        }, 'preference_obligations':{}}
        phases = []
        challenged = False

        async def plan(_, context):
            nonlocal challenged
            phase = context['phase']
            phases.append(phase)
            if phase == 'ASSESSMENT':
                corrected = bool(context['validation_feedback'])
                if corrected:
                    self.assertIn('no valid product-scoped contradiction', context['validation_feedback'][0])
                    self.assertNotIn('wool cover', context['validation_feedback'][0])
                    prior = context['previous_response']['assessments'][0]
                    self.assertEqual(prior['evidence_refs'], ['ref'])
                    self.assertNotIn('reason', prior)
                self.assertEqual(context['evidence_refs_by_sku'], {'V':['ref']})
                return {'assessments':[{'sku':'V', 'requirement_id':'R1', 'knowledge_status':'KNOWN',
                         'alignment':'MODERATE', 'confidence':'LOW', 'evidence_refs':['ref'],
                         'reason':'A mesh cover may aid airflow' if corrected else 'Measured cooling all night',
                         'limitations':['Manufacturer construction documentation']}]}
            if phase == 'ASSESSMENT_GROUNDING':
                self.assertEqual(set(context['evidence_registry']), {'ref'})
                if not challenged:
                    challenged = True
                    return {'issues':[{'sku':'V', 'category':'INCORRECT_FACT', 'claim':'Measured cooling all night',
                                       'issue':'The other product has a wool cover', 'source_ref':'outside',
                                       'source_quote':'wool cover'}]}
                if 'Measured' in context['proposed_output']['assessments'][0]['reason']:
                    return {'issues':[{'sku':'V', 'category':'SOURCE_SCOPE', 'claim':'Measured cooling all night',
                                       'issue':'Mesh cover is documented; measurements are unavailable'}]}
                return {'issues':[]}
            if phase == 'RANKING':
                return {'ranked_skus':['V'], 'ranking_rationale':{'V':'Documented mesh cover may aid airflow'}}
            self.assertEqual(phase, 'RANKING_GROUNDING')
            return {'issues':[]}

        result, accepted, stages, _ = await run(
            plan, state, rows, requirements, {}, [], [], [], [], [], [], verify_grounding=True,
        )
        self.assertEqual(result['ranked_skus'], ['V'])
        self.assertEqual(accepted['assessments'][0]['reason'], 'A mesh cover may aid airflow')
        self.assertEqual(stages['RANKING'], 'PASS')
        self.assertEqual(phases, ['ASSESSMENT','ASSESSMENT_GROUNDING','ASSESSMENT','ASSESSMENT_GROUNDING',
                                  'RANKING','RANKING_GROUNDING'])

    async def test_premium_review_checks_both_sources_and_allows_lower_price_correction(self):
        rows = [{'category':'TOP_MATCH', 'product_sku':sku, 'candidate':{'sku':sku, 'price':price}}
                for sku, price in [('A', 2599), ('B', 999)]]
        requirements = [{'id':'R1', 'description':'Cooling', 'requirement_type':'PREFERENCE'}]
        state = {'evidence_registry':{
            'a':{'product_skus':['A'], 'source_type':'STRUCTURED', 'content':'Graphite strips designed to remove heat'},
            'b':{'product_skus':['B'], 'source_type':'MANUFACTURER', 'content':'Graphite layer designed to pull heat away'},
        }, 'preference_obligations':{}}
        premiums = []
        measured = False
        blend = False
        reject = False

        async def plan(_, context):
            phase = context['phase']
            if phase == 'ASSESSMENT':
                return {'assessments':[
                    {'sku':sku, 'requirement_id':'R1', 'knowledge_status':'KNOWN', 'alignment':alignment,
                     'confidence':'MODERATE', 'evidence_refs':[sku.lower()], 'reason':'Documented cooling feature',
                     'limitations':['Manufacturer claim']}
                    for sku, alignment in [('A','STRONG'), ('B','MODERATE')]
                ]}
            if phase == 'COMPARISON':
                corrected = bool(context['validation_feedback'])
                return {'comparisons':{'P1':{'preferred_sku':'A',
                        'overall_reason':'A costs less' if corrected else 'A cools better',
                        'tradeoffs':[], 'preference_comparisons':{
                            'R1':{'alignment_outcome':'COMPARABLE' if corrected else 'A',
                                  'reason':'Both manufacturers claim cooling benefits' if corrected else 'A cools better'}
                        }}}}
            if phase == 'COMPARISON_GROUNDING':
                premiums.append(context['premium_pairs'])
                if context['premium_pairs']:
                    self.assertEqual(
                        context['output_schema']['properties']['premium_verdicts']['required'], ['P1']
                    )
                    return {'issues': [], 'premium_verdicts': {'P1': {
                        'verdict':'UNSUPPORTED' if reject else 'SUPPORTED',
                        'requirement_id':'R1', 'basis':'COMPARATIVE_EVIDENCE',
                        'higher_quote':'22oz SILK & HOLLO FIBRE' if blend else 'Measured 5 degree improvement',
                        'lower_quote':('10oz SILK & HOLLO FIBRE' if blend else
                                       'Measured 2 degree improvement' if measured else 'Graphite layer designed to pull heat away'),
                        'evidence_difference':'A cools better',
                    }}}
            if phase.endswith('_GROUNDING'):
                return {'issues':[]}
            self.assertEqual(phase, 'RANKING')
            if measured:
                return {'ranked_skus':['A','B'], 'ranking_rationale':{
                    'A':'Greater measured cooling at a higher price', 'B':'Lower price'}}
            return {'ranked_skus':['B','A'], 'ranking_rationale':{'B':'Lower price','A':'No documented advantage'}}

        result, accepted, status, _ = await run(
            plan, state, rows, requirements, {}, [], [], [], [], [], [], verify_grounding=True,
        )
        self.assertEqual(result['ranked_skus'], ['B','A'])
        self.assertEqual(status['COMPARISON'], 'PASS')
        self.assertEqual(accepted['comparisons'][0]['preferred_sku'], 'B')
        self.assertIn('B costs $1600 less', accepted['comparisons'][0]['overall_reason'])
        self.assertEqual(len(premiums), 2)
        first, second = premiums
        self.assertEqual(second, {})
        self.assertEqual(first['P1']['extra_cost'], '1600')
        self.assertEqual(first['P1']['advantages'][0]['evidence_refs'], ['a'])
        self.assertEqual(first['P1']['advantages'][0]['comparison_evidence_refs'], ['b'])
        measured = True
        state['evidence_registry']['a']['content'] = 'Measured 5 degree improvement under protocol Q'
        state['evidence_registry']['b']['content'] = 'Measured 2 degree improvement under protocol Q'
        result, accepted, _, _ = await run(
            plan, state, rows, requirements, {}, [], [], [], [], [], [], verify_grounding=True,
        )
        self.assertEqual(result['ranked_skus'], ['A','B'])
        self.assertEqual(accepted['comparisons'][0]['preferred_sku'], 'A')

        measured = False
        blend = True
        requirements[0]['description'] = 'Documented natural materials'
        state['evidence_registry']['a']['content'] = '22oz SILK & HOLLO FIBRE'
        state['evidence_registry']['b']['content'] = '10oz SILK & HOLLO FIBRE'
        validation = []
        result, accepted, _, _ = await run(
            plan, state, rows, requirements, {}, [], [], [], [], validation, [], verify_grounding=True,
        )
        self.assertEqual(result['ranked_skus'], ['B','A'])
        self.assertIn('two weights for the same blend', validation[0]['errors'][0])

        blend = False
        reject = True
        premiums.clear()
        result, accepted, status, _ = await run(
            plan,state,rows,requirements,{},[],[],[],[],[],[],verify_grounding=True,
        )
        self.assertEqual(result['ranked_skus'], ['B','A'])
        self.assertEqual(status['COMPARISON'], 'PASS')
        self.assertEqual(len(premiums), 1)
        self.assertEqual(accepted['comparisons'][0]['preference_comparisons'][0]['relative_alignment'], 'UNCERTAIN')

    async def test_mandatory_findings_reject_quote_from_different_product(self):
        rows = [{'category':'TOP_MATCH', 'product_sku':'X2', 'candidate':{'sku':'V', 'price':100}}]
        requirements = [{'id':'R1', 'description':'No memory foam', 'requirement_type':'EXCLUSION'}]
        state = {'evidence_registry':{
            'x2':{'product_skus':['X2'], 'content':{'retrieval_text':'Convoluted comfort foam'}},
            'x1':{'product_skus':['X1'], 'content':{'retrieval_text':'Advanced memory foam'}},
        }, 'preference_obligations':{}}
        reviews = []

        async def plan(_, context):
            if context['phase'] == 'ASSESSMENT':
                corrected = bool(context['validation_feedback'])
                if corrected:
                    self.assertIn('copy a literal supporting excerpt', context['validation_feedback'][0])
                return {'assessments':[{
                    'sku':'V', 'requirement_id':'R1', 'knowledge_status':'UNKNOWN' if corrected else 'KNOWN',
                    'alignment':'UNKNOWN' if corrected else 'CONTRARY',
                    'confidence':'INSUFFICIENT' if corrected else 'HIGH', 'evidence_refs':['x2'],
                    'reason':'Material unverified' if corrected else 'Contains memory foam',
                    'limitations':['Manufacturer sheet'],
                    'mandatory_quote':'' if corrected else 'Advanced memory foam',
                }]}
            self.assertEqual(context['phase'], 'ASSESSMENT_GROUNDING')
            reviews.append(context['proposed_output']['assessments'][0]['mandatory_satisfied'])
            return {'issues':[]}

        result, accepted, _, _ = await run(
            plan, state, rows, requirements, {}, [], [], [], [], [], [], verify_grounding=True,
        )
        self.assertEqual(reviews, ['UNKNOWN'])
        self.assertEqual(result['ranked_skus'], [])
        self.assertEqual(accepted['assessments'][0]['mandatory_satisfied'], 'UNKNOWN')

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
                        if case['id'] == 'S06':
                            return {'tool':'finish', 'reason':'No relevant evidence in fixture'}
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
                self.assertEqual(result['investigation_stop'], 'PLANNER_FINISHED')
                self.assertEqual(result['top_matches'], [])
                self.assertEqual(result['validated_intermediate_results']['excluded_primary_skus'], ['V'])

    async def test_duplicate_retrieval_can_finish_only_after_required_coverage(self):
        req = {'size':'queen', 'postal_code':'77479', 'delivery_date':'2026-12-04',
               'budget':3000, 'preferences':['Prefer firm']}
        dispatched = []

        async def call(name, args):
            dispatched.append(name)
            if name == 'search_products':
                return {'source':'BIGCOMMERCE', 'size':'queen', 'postal_code':'77479',
                        'candidates':[{'sku':'V', 'product_id':'1', 'product_sku':'P',
                                       'size':'queen', 'price':'1000', 'currency':'USD'}]}
            if name == 'check_fulfillment_feasibility':
                return {'status':'SUCCESS', 'results':[{'sku':'V', 'status':'AVAILABLE',
                        'reason_code':'REQUESTED_DATE_FEASIBLE', 'promise_source':'SIMULATED_ATP',
                        'requested_quantity':1, 'available_quantity':1,
                        'requested_delivery_date':req['delivery_date'],
                        'earliest_delivery_date':req['delivery_date']}]}
            self.assertEqual(name, 'get_product_details')
            return {'product':{'id':1, 'description':'Firm'}}

        async def plan(_, context):
            phase = context['phase']
            if phase == 'INTERPRETATION':
                return {'requirements':[{'id':'R1', 'desired_outcome':'Firm', 'requirement_type':'PREFERENCE',
                        'priority':'UNSPECIFIED', 'priority_reason':'Unspecified',
                        'attribute_codes':[], 'semantic_query':'Firmness'}]}
            if phase == 'INVESTIGATION':
                return {'tool':'get_product_details', 'arguments':{'product_id':1},'reason':'Check firmness'}
            if phase == 'ASSESSMENT':
                return {'assessments':[{'sku':'V', 'requirement_id':'R1', 'knowledge_status':'KNOWN',
                        'alignment':'STRONG', 'confidence':'MODERATE', 'evidence_refs':['T3'],
                        'reason':'Catalog describes a firm surface', 'limitations':['Retailer description']}]}
            return {'ranked_skus':['V'], 'ranking_rationale':{'V':'Catalog describes a firm surface'}}

        for search_available, expected_stop in [(False, 'COVERAGE_COMPLETE'), (True, 'RECOVERY_STALLED')]:
            with self.subTest(search_available=search_available):
                dispatched.clear()
                tools = {'get_product_details':{}}
                if search_available:
                    tools['search_manufacturer_knowledge'] = {}
                result = await advise(req, call, plan, generalized=True, tool_schemas=tools)
                self.assertEqual(result['investigation_stop'], expected_stop)
                self.assertEqual(bool(result['top_matches']), not search_available)
                self.assertEqual(dispatched.count('get_product_details'), 1)
