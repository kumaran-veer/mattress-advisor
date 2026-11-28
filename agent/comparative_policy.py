"""Synthesis-only comparative contract; host validates consistency, not semantic truth."""
from decimal import Decimal
from agent.evidence_registry import reference_ok

PROMPT = '''Return evidence_basis for every preference assessment. Documented construction and manufacturer claims are not independent performance tests. Explain specific limitations; do not downgrade semantic-only evidence merely for missing structured data. For every higher-ranked TOP_MATCH and every cheaper lower-ranked TOP_MATCH, return one premium_comparison. Compare actual documented differences, not reference counts or price. JUSTIFIED requires a specific customer-relevant incremental benefit and evidence for both products. If the premium is NOT_ESTABLISHED, revise ranking rather than retaining the expensive product ahead of that cheaper option. Missing evidence alone does not establish superiority. If uncertain, describe uncertainty; do not fabricate benefits. Attribute claims to manufacturers. Compare features relevant to expressed preferences only. No ordinal claims in rationale. During correction reconsider the ranking and all comparisons together.''' 

def extend_schema(schema):
    def obj(p): return {'type':'object','properties':p,'required':list(p),'additionalProperties':False}
    s={'type':'string'}; b={'type':'boolean'}; a={'type':'array','items':s}
    for v in schema['properties']['assessments']['properties'].values():
        entry=v['items']; entry['properties']['evidence_basis']=obj({'construction_documented':b,'manufacturer_benefit_claim':b,'independent_performance_evidence':b,'limitations':a}); 
        if 'evidence_basis' not in entry['required']: entry['required'].append('evidence_basis')
    schema['properties']['premium_comparisons']={'type':'array','items':obj({'sku':s,'comparison_sku':s,'preference':s,'premium_justification':{'type':'string','enum':['JUSTIFIED','NOT_ESTABLISHED']},'incremental_benefit':s,'reason':s,'evidence_refs':a,'comparison_evidence_refs':a})}
    if 'premium_comparisons' not in schema['required']: schema['required'].append('premium_comparisons')
    return schema

def required_pairs(order,rows):
    prices={r['candidate']['sku']:Decimal(str(r['candidate']['price'])) for r in rows if r['category']=='TOP_MATCH'}
    return {(a,b):str(prices[a]-prices[b]) for i,a in enumerate(order) for b in order[i+1:] if a in prices and b in prices and prices[a]>prices[b]}

def validate(action,rows,req,evidence,index):
    errors=[]; by={r['candidate']['sku']:r for r in rows}; prefs=req.get('preferences',[])
    for sku,entries in action.get('assessments',{}).items():
        if sku not in by: continue
        for x in entries:
            basis=x.get('evidence_basis'); flags=('construction_documented','manufacturer_benefit_claim','independent_performance_evidence')
            if not isinstance(basis,dict) or any(type(basis.get(k)) is not bool for k in flags) or not isinstance(basis.get('limitations'),list) or not all(isinstance(t,str) and t.strip() for t in basis['limitations']):
                errors.append(f'{sku}: missing or invalid evidence_basis for {x.get("preference")}'); continue
            if basis['independent_performance_evidence']:
                errors.append(f'{sku}: independent performance evidence not established by current source contract')
            if x.get('status')=='SUPPORTED' and not (basis['construction_documented'] or basis['manufacturer_benefit_claim']): errors.append(f'{sku}: SUPPORTED needs documented basis')
            if not basis['limitations']: errors.append(f'{sku}: disclose evidence limitations')
    pairs=required_pairs(action.get('ranked_skus',[]),rows); seen=set(); comparisons=action.get('premium_comparisons')
    if not isinstance(comparisons,list): return errors+['premium_comparisons: required array']
    for c in comparisons:
        if not isinstance(c,dict): errors.append('premium_comparisons: invalid entry'); continue
        pair=(c.get('sku'),c.get('comparison_sku'))
        if pair not in pairs or pair in seen: errors.append('premium_comparisons: unexpected or duplicate pair '+str(pair)); continue
        seen.add(pair); a,b=pair
        if c.get('premium_justification')!='JUSTIFIED': errors.append(f'premium_comparisons: {a} over {b} premium not established; revise ranking')
        if c.get('preference') not in prefs or any(not isinstance(c.get(k),str) or not c[k].strip() for k in ('incremental_benefit','reason')): errors.append(f'premium_comparisons: {a} over {b} requires expressed preference and specific benefit')
        for sku,key in ((a,'evidence_refs'),(b,'comparison_evidence_refs')):
            refs=c.get(key); assessed={ref for x in action.get('assessments',{}).get(sku,[]) if x.get('preference')==c.get('preference') for ref in x.get('evidence_refs',[])}
            if not isinstance(refs,list) or not refs or any(not reference_ok(ref,by[sku],evidence,index) or ref not in assessed for ref in refs): errors.append(f'premium_comparisons: {sku} invalid preference evidence for {pair}')
    for pair in sorted(set(pairs)-seen): errors.append('premium_comparisons: missing pair '+str(pair))
    return errors

def output_comparisons(action,rows):
    pairs=required_pairs(action.get('ranked_skus',[]),rows)
    return [{**c,'incremental_cost':pairs[(c['sku'],c['comparison_sku'])]} for c in action.get('premium_comparisons',[]) if (c['sku'],c['comparison_sku']) in pairs]
