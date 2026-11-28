"""Bounded staged synthesis. No retrieval or commercial gate changes."""
import re
from decimal import Decimal
from itertools import combinations
from agent import comparative_policy as policy
from agent.recommendation_policies import EVIDENCE_POLICY, VALUE_POLICY

async def run(plan,state,rows,req,evidence,schema,assessment_errors,alternative_errors,attempts,errors,initial,corrections,validation,planner):
    base=policy.extend_schema(schema)['properties']; accepted={}; stages={}; omitted=[]
    top=[r for r in rows if r['category']=='TOP_MATCH']; ids=[r['candidate']['sku'] for r in top]
    prices={r['candidate']['sku']:Decimal(str(r['candidate']['price'])) for r in top}
    pairs={ (a,b):str(prices[a]-prices[b]) for a,b in combinations(sorted(ids,key=lambda x:(-prices[x],x)),2) if prices[a]>prices[b] }
    def obj(p): return {'type':'object','properties':p,'required':list(p),'additionalProperties':False}
    async def stage(name,prompt,props,check,extra):
        previous=None; feedback=[]
        for i in range(3):
            record={'phase':name,'attempt':i+1,'status':'STARTED'}; attempts.append(record)
            try:
                action=await plan(prompt+'\n'+EVIDENCE_POLICY+'\n'+VALUE_POLICY.replace(' Do not rank yet during investigation.',''),{**state,**extra,'phase':name,'output_schema':obj(props),'previous_response':previous,'validation_feedback':feedback})
                if not isinstance(action,dict): raise ValueError('Expected an object')
                record['status']='RESPONSE_RECEIVED'; planner.append(action); (initial if i==0 else corrections).append({'phase':name,'response':action})
                feedback=check(action)
            except Exception as exc:
                record['status']='ERROR'; errors.append({'phase':name,'attempt':i+1,'error_type':type(exc).__name__,'message':re.sub(r'sk-[A-Za-z0-9_-]+','[REDACTED]',str(exc))[:2000]}); break
            if not feedback:
                stages[name]='PASS'; return action
            validation.append({'phase':name,'iteration':i+1,'errors':feedback}); previous=action
        stages[name]='FAILED'; return None
    def assess_check(a):
        if not isinstance(a.get('assessments'),dict): return ['assessments required']
        fake={**a,'ranking_rationale':{r['candidate']['sku']:'pending ranking' for r in rows},'ranked_skus':[],'premium_comparisons':[]}
        e=assessment_errors(fake,rows,req,evidence)
        if not e: e+=policy.validate(fake,rows,req,evidence,state['evidence_registry'])
        return e
    a=await stage('ASSESSMENT','Assess every expressed preference for every eligible product. Do not rank or compare yet. Explain evidence limitations for every assessment, including UNKNOWN. Cite product-specific evidence. Apply the same standard to semantic and structured evidence.',{'assessments':base['assessments']},assess_check,{})
    if not a: return {},accepted,stages,omitted
    accepted['assessments']=a['assessments']
    # Reuse comparative validator for individual pairs; NOT_ESTABLISHED is valid at this stage.
    def compare_check(c):
        entries=c.get('premium_comparisons'); seen=set(); e=[]
        if not isinstance(entries,list): return ['premium_comparisons required']
        for x in entries:
            pair=(x.get('sku'),x.get('comparison_sku'))
            if pair not in pairs or pair in seen: e.append('Unexpected or duplicate pair '+str(pair)); continue
            seen.add(pair)
            if x.get('premium_justification') not in ('JUSTIFIED','NOT_ESTABLISHED','UNCERTAIN'): e.append('Invalid conclusion '+str(pair))
            if x.get('preference') not in req['preferences'] or not all(isinstance(x.get(k),str) and x[k].strip() for k in ('reason','incremental_benefit')): e.append('Missing preference or explanation '+str(pair))
            for sku,key in zip(pair,('evidence_refs','comparison_evidence_refs')):
                refs=x.get(key); allowed={v for y in accepted['assessments'][sku] if y['preference']==x.get('preference') for v in y['evidence_refs']}
                if not isinstance(refs,list) or any(v not in allowed for v in refs) or (x.get('premium_justification')=='JUSTIFIED' and not refs): e.append('Invalid evidence '+str(pair)+' '+sku)
        return e+['Missing pair '+str(p) for p in sorted(set(pairs)-seen)]
    if len(pairs)>120:
        stages['COMPARISON']='SCOPE_LIMIT'; return {},accepted,stages,omitted
    import copy
    cp=copy.deepcopy(base['premium_comparisons']); cp['items']['properties']['premium_justification']['enum'].append('UNCERTAIN')
    c=await stage('COMPARISON','Compare every supplied pair, expensive product first. Do not rank. JUSTIFIED only for evidenced incremental customer benefit; NOT_ESTABLISHED or UNCERTAIN are valid conclusions. Cite only references from the validated assessment for the selected preference. Explain uncertainty rather than inventing benefits.',{'premium_comparisons':cp},compare_check,{'validated_assessments':accepted['assessments'],'required_pairs':[{'sku':a,'comparison_sku':b,'incremental_cost':v} for (a,b),v in pairs.items()]}) if pairs else {'premium_comparisons':[]}
    if not c: return {},accepted,stages,omitted
    stages['COMPARISON']='PASS'; accepted['comparisons']=[{**x,'incremental_cost':pairs[x['sku'],x['comparison_sku']]} for x in c['premium_comparisons']]
    def rank_check(r):
        order=r.get('ranked_skus',[]); rationale=r.get('ranking_rationale',{})
        if not isinstance(order,list) or len(order)!=len(ids) or set(order)!=set(ids): return ['Rank exactly these TOP_MATCH SKUs: '+str(ids)]
        e=[s+': missing rationale' for s in ids if not isinstance(rationale.get(s),str) or not rationale[s].strip()]
        by={(x['sku'],x['comparison_sku']):x for x in accepted['comparisons']}
        for pair in policy.required_pairs(order,rows):
            if by[pair]['premium_justification']!='JUSTIFIED': e.append('Ranking conflicts with validated premium conclusion '+str(pair))
        return e
    r=await stage('RANKING','Rank exactly the supplied TOP_MATCH SKUs, not alternatives. Use validated assessments and comparisons without changing them. A premium product may precede a cheaper one only when the comparison is JUSTIFIED. Provide rationale. Optional alternatives must show stronger preference support; omit weak alternatives.',{'ranked_skus':base['ranked_skus'],'ranking_rationale':obj({s:{'type':'string'} for s in ids}),'alternatives':base['alternatives']},rank_check,{'top_match_skus':ids,'validated_assessments':accepted['assessments'],'validated_comparisons':accepted['comparisons']})
    if not r: return {},accepted,stages,omitted
    decision={**r,'assessments':accepted['assessments'],'premium_comparisons':accepted['comparisons']}; good=[]
    for alt in r.get('alternatives',[]):
        e=alternative_errors({**decision,'alternatives':[alt]},rows,req)
        if e: omitted.append({'alternative':alt,'errors':e})
        else: good.append(alt)
    decision['alternatives']=good
    return decision,accepted,stages,omitted
