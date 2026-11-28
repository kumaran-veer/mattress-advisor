"""Resolve evidence references without confusing retrieval scope with evidence ownership."""
def registry(evidence, rows, *, scoped_catalog=False):
    out={}
    for ref,data in evidence.items():
        if not isinstance(data,dict): continue
        if ref=='T1':
            if scoped_catalog:
                for row in rows:
                    sku = row.get('product_sku')
                    product_id = str(row['candidate'].get('product_id'))
                    if sku and product_id in data:
                        out[f'{ref}:{sku}'] = {'source_type':'CATALOG','product_skus':[sku],
                                               'tool_ref':ref,'content':data[product_id]}
            else:
                out[ref]={'source_type':'CATALOG','product_skus':[r.get('product_sku') for r in rows if str(r['candidate'].get('product_id')) in data], 'tool_ref':ref}
        for p in data.get('products',[]):
            if isinstance(p,dict) and p.get('product_sku'):
                key=ref+':'+p['product_sku']; out[key]={'source_type':'STRUCTURED','product_skus':[p['product_sku']],'tool_ref':ref,'content':p}
        for p in data.get('results',[]):
            if isinstance(p,dict) and p.get('chunk_id') and p.get('product_skus'):
                key=p['chunk_id']; record={'source_type':'MANUFACTURER','product_skus':p['product_skus'],'tool_ref':ref,'content':p}
                if key in out and out[key]['product_skus']!=record['product_skus']: out[key]['product_skus']=[]
                else: out[key]=record
        p=data.get('product',{})
        if isinstance(p,dict) and p.get('id') is not None:
            out[ref]={'source_type':'CATALOG_DETAIL','product_skus':[r.get('product_sku') for r in rows if str(r['candidate'].get('product_id'))==str(p['id'])],'tool_ref':ref}
            if scoped_catalog:
                out[ref]['content'] = data
    return out

def reference_ok(ref,row,evidence,index,unknown=False):
    if not isinstance(ref,str): return False
    parent=row.get('product_sku')
    if ref in index: return parent is not None and parent in index[ref]['product_skus']
    if ref=='T1' and ref in evidence: return unknown or not evidence[ref]  # legacy empty catalog mocks
    data=evidence.get(ref)
    if isinstance(data,dict):
        owners={p for v in index.values() if v['tool_ref']==ref for p in v['product_skus']}
        return parent is not None and parent in owners
    return False

def coverage(evidence,rows,trace):
    idx=registry(evidence,rows); result={}
    for row in rows:
        p=row.get('product_sku'); hits=[v for v in idx.values() if p and p in v['product_skus']]
        result[p]={'catalog':any(v['source_type']=='CATALOG' for v in hits),'structured_records':sum(v['source_type']=='STRUCTURED' for v in hits),'semantic_chunks':sum(v['source_type']=='MANUFACTURER' for v in hits),'attempted_tools':sorted({t['tool'] for t in trace if t.get('status')=='OK' and p in t.get('arguments',{}).get('product_skus',[])})}
    return result

def clean(action,req,rows,alternative_errors):
    import copy
    action=copy.deepcopy(action); changes=[]; prefs=req.get('preferences',[])
    if not prefs: return action,changes
    assessments=action.get('assessments',{})
    if isinstance(assessments,dict):
        for sku,entries in assessments.items():
            if isinstance(entries,list):
                kept=[x for x in entries if not isinstance(x,dict) or x.get('preference') in prefs]
                if len(kept)!=len(entries): changes.append({'sku':sku,'removed_unexpected_preferences':len(entries)-len(kept)})
                assessments[sku]=kept
    alts=action.get('alternatives',[])
    if isinstance(alts,list) and isinstance(assessments,dict):
        kept=[]
        for a in alts:
            if not isinstance(a,dict) or a.get('preference') not in prefs: changes.append({'removed_invalid_alternative':a})
            else: kept.append(a)
        action['alternatives']=kept
    return action,changes


def investigation_gaps(evidence, rows, trace, preferences):
    """Track retrieval attempts, not semantic entailment. Prioritize within-budget matches."""
    idx=registry(evidence,rows); result={}
    for row in rows:
        p=row.get('product_sku')
        if not p: continue
        calls=[t for t in trace if t.get('status')=='OK' and p in t.get('arguments',{}).get('product_skus',[])]
        structured=[t for t in calls if t['tool']=='get_product_attributes']
        targeted=[t for t in calls if t['tool']=='search_manufacturer_knowledge' and len(t['arguments']['product_skus'])==1]
        shared=[t for t in calls if t['tool']=='search_manufacturer_knowledge' and len(t['arguments']['product_skus'])>1]
        hits=[v for v in idx.values() if p in v['product_skus'] and v['source_type']=='MANUFACTURER']
        facts=[v['content'].get('attributes',{}) for v in idx.values() if p in v['product_skus'] and v['source_type']=='STRUCTURED']
        codes=sorted({k for f in facts for k,a in f.items() if isinstance(a,dict) and a.get('values') and a.get('status')!='UNKNOWN'})
        # A shared search miss is not a product-specific investigation.
        gap=bool(preferences and row['category']=='TOP_MATCH' and shared and not hits and not structured and not targeted)
        result[p]={'category':row['category'],'preferences_to_assess':list(preferences),'structured_attempts':len(structured),'structured_codes_with_values':codes,'targeted_semantic_attempts':len(targeted),'shared_semantic_attempts':len(shared),'semantic_chunk_ids':[v['content']['chunk_id'] for v in hits],'state':'EVIDENCE_FOUND' if hits or codes else 'INCONCLUSIVE' if calls else 'NOT_INVESTIGATED','requires_followup':gap,'semantic_sufficiency':'NOT_VERIFIED'}
    return result

# Conservative lexical routing for common preferences; unknown language remains planner-owned.
PREFERENCE_CODES = {'motion isolation':'motion_isolation_features','motion transfer':'motion_isolation_features','cooling':'cooling_construction_features','temperature':'cooling_construction_features','firmness':'overall_firmness','latex':'contains_latex','edge support':'edge_support_construction','adjustable base':'adjustable_base_compatible'}

def preference_obligations(evidence, rows, trace, preferences, tools=None):
    idx=registry(evidence,rows); out={}
    available=set(tools) if tools is not None else {'get_product_attributes','search_manufacturer_knowledge'}
    for row in rows:
        p=row.get('product_sku'); pid=str(row['candidate'].get('product_id'))
        if not p: continue
        records=[v for v in idx.values() if p in v['product_skus']]
        calls=[t for t in trace if t.get('status')=='OK' and p in t.get('arguments',{}).get('product_skus',[])]
        catalog=evidence.get('T1',{}).get(pid,{})
        for pref in preferences:
            code=next((v for k,v in PREFERENCE_CODES.items() if k in pref.lower()),None)
            facts=[v['content'].get('attributes',{}).get(code,{}) for v in records if v['source_type']=='STRUCTURED']
            known=any(a.get('status')=='KNOWN' and a.get('values') for a in facts)
            structured=any(t['tool']=='get_product_attributes' and (not t['arguments'].get('attribute_codes') or code in t['arguments']['attribute_codes']) for t in calls)
            hits=[v['content'] for v in records if v['source_type']=='MANUFACTURER']
            # A passage is a candidate for interpretation, not proof of performance.
            targeted=any(t['tool']=='search_manufacturer_knowledge' and len(t['arguments']['product_skus'])==1 for t in calls)
            shared=any(t['tool']=='search_manufacturer_knowledge' for t in calls)
            issues=[q for q in catalog.get('quality_issues',[]) if q.get('code')=='COOLING_TEMPERATURE_DISTINCTION' and code=='cooling_construction_features']
            priority=row['category']=='TOP_MATCH'
            semantic_open='search_manufacturer_knowledge' in available and not targeted
            structured_open='get_product_attributes' in available and not structured
            # Only block after an investigation has exposed a material gap; preserve planner discretion on initial scope.
            gap=priority and ((structured and not known and not hits and semantic_open) or (shared and not hits and not targeted and (structured_open or semantic_open)) or (bool(issues) and not hits and semantic_open))
            state='POTENTIAL_CONFLICT' if issues else 'CONSTRUCTION_FOUND' if known else 'PASSAGES_FOR_REVIEW' if hits else 'INCONCLUSIVE' if structured or targeted else 'NOT_INVESTIGATED'
            out.setdefault(p,[]).append({'preference':pref,'attribute_code':code,'structured_known':known,'structured_attempted':structured,'semantic_chunk_ids':[h['chunk_id'] for h in hits],'targeted_semantic_attempted':targeted,'source_quality_issues':issues,'state':state,'requires_followup':gap,'available_sources':sorted(available & {'get_product_attributes','search_manufacturer_knowledge'}),'semantic_sufficiency':'NOT_VERIFIED'})
    return out
