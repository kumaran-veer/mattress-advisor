"""Offline vocabulary review and conservative structured reconciliation."""
import argparse, copy, json, re
from pathlib import Path
from collections import Counter, defaultdict
from .structured_vocabulary import digest, norm, grouping, RULES
from .structured_vocabulary import LATER_RULES
from .structured_value_merge import merge, ids, unique
from .structured_derivation import derive
from .attribute_registry import validate, index
from .structured_vocabulary import resolve
from .structured_attribute_extraction import prepare as prepare_source
from .attribute_projection import source_text
from .structured_context_rules import coil_scope, mapping_ok

def require(ok,msg):
    if not ok: raise ValueError(msg)

def context(d,s,m,r,p,c):
    require(d['status']=='DRAFT_PENDING_REVIEW' and not d['summary']['failed_calls'],'Extraction not ready')
    require(s['status']=='VOCABULARY_APPROVED' and d['approved_vocabulary_sha256']==digest(s),'Snapshot mismatch')
    base=[s[k] for k in ('registry','vocabularies','materials')]; validate(*base)
    require(d['source_sha256']['registry']==digest(base),'Registry mismatch')
    for k,o in [('manifest',m),('representation',r),('report',p)]: require(d['source_sha256'][k]==digest(o),'Source mismatch '+k)
    require(d['source_sha256']['semantic']==[digest(c)],'Discovery mismatch')
    blocks,links,_,_=prepare_source(m,r,p,[c]); vendors={x['product_sku']:doc['vendor_id'] for doc in m['documents'] for x in doc['registrations']}; attrs={a['code']:a for a in s['registry']['attributes']}
    keys=[(a['product_sku'],a['attribute_code']) for a in d['assessments']]; require(len(keys)==len(set(keys)) and set(keys)=={(sku,a) for sku in vendors for a in attrs},'Assessment coverage mismatch')
    values=[v['value_id'] for a in d['assessments'] for v in a['values']]; require(len(values)==len(set(values)),'Duplicate value ID')
    require(all(a['approval_status']=='PENDING_REVIEW' and all(v['approval_status']=='PENDING_REVIEW' for v in a['values']) for a in d['assessments']),'Unexpected approval')
    return blocks,links,vendors,attrs

def entries(s,a):
    voc=a['vocabulary']; return s['materials']['materials'] if voc=='materials' else s['vocabularies']['vocabularies'][voc]

def scoped_digest(s,vendor):
    r,v,m=copy.deepcopy([s[k] for k in ('registry','vocabularies','materials')]); attrs={a['code']:a for a in r['attributes']}
    for alias in s['scoped_aliases']:
        if alias['vendor'] not in (None,vendor): continue
        a=attrs[alias['attribute']]; es=m['materials'] if a['vocabulary']=='materials' else v['vocabularies'][a['vocabulary']]
        next(e for e in es if e['code']==alias['code'])['aliases'].append(alias['alias'])
    return digest([r,v,m])

def worksheet(d,s,m,r,p,c):
    _,_,vendors,attrs=context(d,s,m,r,p,c); groups=defaultdict(list); seen=set()
    for q in d['vocabulary_requests']:
        a=q['attribute_code']; sku=q['product_sku']; rid=q['request_id']; require(rid not in seen and q['base_sha256']==scoped_digest(s,vendors[sku]) and q['evidence_ids'] and sku in vendors and attrs[a]['vocabulary'],'Invalid request'); seen.add(rid)
        groups[a,grouping(a,norm(q['original_value'])),vendors[sku] if a=='overall_firmness' else None].append(q)
    items=[]
    for (a,t,vendor),qs in sorted(groups.items()):
        suggestion=LATER_RULES.get((a,t),RULES.get((a,t),('DEFER',None,'Requires evidence-backed review.')))
        resolved={resolve(s,a,q['original_value'],vendors[q['product_sku']]) for q in qs}
        if len(resolved)==1 and None not in resolved: suggestion=('MAP_TO_EXISTING',next(iter(resolved)),'Existing approved alias.')
        if suggestion[0]=='APPROVE_NEW_VALUE' and suggestion[1] in {e['code'] for e in entries(s,attrs[a])}: suggestion=('MAP_TO_EXISTING',suggestion[1],suggestion[2])
        items.append(dict(group_id=digest([a,t,vendor,sorted(q['request_id'] for q in qs)]),attribute_code=a,group_label=t,vendor=vendor,requests=qs,suggestion=dict(zip(('action','canonical_code','reason'),suggestion)),decision=dict(action=None,canonical_code=None,scope=None,family=None,natural=None,reason=None)))
    return dict(stage='STRUCTURED_VOCABULARY_REVIEW_V1',status='PENDING_REVIEW',reviewer=None,source_sha256=digest(d),snapshot_sha256=digest(s),groups=items,summary=dict(requests=len(seen),groups=len(items),llm_calls=0))

def safe_mapping(a,code,v,blocks):
    """Context rules by attribute, not by newly approved alias. Fail closed."""
    raw=norm(v['original_value']); quotes=[norm(e['quote']) for e in v['evidence']]
    texts=[source_text(blocks[e['id']]) for e in v['evidence']]
    if a=='overall_firmness':
        return any(raw==norm(line) for t in texts for line in t.splitlines()) and not v.get('component')
    if a=='foundation_requirements':
        return v['relationship']=='COMPATIBLE' and any(re.search(r'\b(?:compatible with|friendly)\b',q) and not re.search(r'\b(?:not|incompatible|except)\b',q) for q in quotes)
    if a=='edge_support_construction':
        return any(re.search(r'\b(?:perimeter|edge)\b',q) and re.search(r'\b(?:encased|encasement|reinforced|coils)\b',q) for q in quotes)
    if a in ('comfort_layer_materials','support_core_materials'):
        # Require a source section, not merely the LLM's component label.
        if a=='comfort_layer_materials':
            return any('comfort layers' in norm(t) and raw in norm(t).split('comfort layers',1)[1].split('support system',1)[0] for t in texts)
        return any(raw in norm(t) and ('support system' in norm(t) or 'perimeter coil count' in norm(t) or 'pocket coil support' in norm(t)) for t in texts)
    # Certification scope and motion mechanism need separate contextual review.
    try: return mapping_ok(a,code,v)
    except KeyError: return False

def reconcile(d,s,m,r,p,c,w):
    blocks,links,vendors,attrs=context(d,s,m,r,p,c); expected=worksheet(d,s,m,r,p,c); clean=copy.deepcopy(w)
    require(w['status']=='REVIEWED' and str(w.get('reviewer') or '').strip(),'Explicit review required'); clean.update(status='PENDING_REVIEW',reviewer=None)
    require(len(clean['groups'])==len(expected['groups']),'Group count changed')
    for g,e in zip(clean['groups'],expected['groups']): g['decision']=e['decision']
    require(clean==expected,'Immutable worksheet changed')
    snap=copy.deepcopy(s); decisions={}; audit=[]
    for g in w['groups']:
        dec=g['decision']; a=g['attribute_code']; action=dec['action']; code=dec['canonical_code']; scope=dec['scope']; require(action in {'MAP_TO_EXISTING','APPROVE_NEW_VALUE','REJECT','DEFER'} and str(dec.get('reason') or '').strip(),'Incomplete decision '+g['group_label'])
        if action in {'REJECT','DEFER'}: require(code is None and scope is None,'Unexpected mapping')
        else:
            es=entries(snap,attrs[a]); codes={e['code'] for e in es}; require(isinstance(code,str) and code!='OTHER' and scope in {'GLOBAL','MANUFACTURER'} and (a!='overall_firmness' or scope=='MANUFACTURER'),'Invalid mapping')
            require((code in codes)==(action=='MAP_TO_EXISTING'),'Invalid code/action')
            if action=='APPROVE_NEW_VALUE':
                e=dict(code=code,aliases=[])
                if attrs[a]['vocabulary']=='materials': e.update(family=dec['family'],natural=dec['natural'])
                es.append(e); index(es)
            for q in g['requests']:
                raw=norm(q['original_value']); vendor=vendors[q['product_sku']] if scope=='MANUFACTURER' else None
                require(index(es).get(raw) in (None,code),'Canonical alias collision')
                require(not any(x['attribute']==a and x['alias']==raw and (x['vendor']==vendor or None in (x['vendor'],vendor)) and x['code']!=code for x in snap['scoped_aliases']),'Scoped alias collision')
                entry=dict(attribute=a,vendor=vendor,alias=raw,code=code)
                if entry not in snap['scoped_aliases']: snap['scoped_aliases'].append(entry)
        for q in g['requests']: decisions[q['product_sku'],a,norm(q['original_value'])]=dec
        audit.append(dict(group_id=g['group_id'],decision=dec,request_ids=[q['request_id'] for q in g['requests']]))
    validate(snap['registry'],snap['vocabularies'],snap['materials']); snap.update(stage='STRUCTURED_VOCABULARY_V1',version=s['version']+1,parent_sha256=digest(s),review_sha256=digest(w),audit=audit,prior_audit=s['audit'],source_sha256=digest(d),summary=dict(Counter(x['decision']['action'] for x in audit)))
    rows=copy.deepcopy(d['assessments']); events=[]
    for row in rows:
        a=row['attribute_code']; sku=row['product_sku']; out=[]
        if attrs[a]['assessment']=='derived': continue
        for v in row['values']:
            def event(action): events.append(dict(sku=sku,attribute=a,value_id=v['value_id'],action=action))
            ev=v['evidence']; valid=bool(ev) and all(e['id'] in blocks and sku in links[e['id']] and norm(e['quote']) and norm(e['quote']) in norm(source_text(blocks[e['id']])) for e in ev)
            model=valid and any(blocks[e['id']]['_scope']=='MODEL' for e in ev); v['evidence_scope']='MODEL_SPECIFIC' if model else 'COLLECTION_ONLY' if valid else 'INVALID'
            if v['status']=='KNOWN' and not model: v.update(prior_normalized_value=v['value'],value=None,status='REVIEW_REQUIRED'); event('EVIDENCE_REVIEW_REQUIRED')
            if v['status']=='PENDING_VOCABULARY_APPROVAL':
                dec=decisions.get((sku,a,norm(v['original_value']))); require(dec is not None,'Untracked vocabulary candidate'); v['vocabulary_disposition']=dec['action']
                if dec['action'] in {'MAP_TO_EXISTING','APPROVE_NEW_VALUE'}:
                    # Vocabulary approval is not fact approval. Require explicit source term and model evidence.
                    if model and norm(v['original_value']) in norm(' '.join(e['quote'] for e in ev)) and resolve(snap,a,v['original_value'],vendors[sku])==dec['canonical_code'] and safe_mapping(a,dec['canonical_code'],v,blocks):
                        v.update(status='KNOWN',value=dec['canonical_code']); event('VOCABULARY_APPLIED')
                    else: v['status']='REVIEW_REQUIRED'; event('EVIDENCE_REVIEW_REQUIRED')
                elif dec['action']=='REJECT': v['status']='REVIEW_REQUIRED'; event('VOCABULARY_REJECTED')
            if a=='coil_count' and v['status']=='KNOWN': coil_scope(v)
            v['free_text_policy']='RESTRICTED_PENDING_CLAIM_REVIEW'
            match=next((x for x in out if x['status']==v['status']=='KNOWN' and x['value']==v['value'] and all(x.get(k)==v.get(k) for k in ('size','applicability','relationship','component','material_role','material_subtype')) and ids(x)&ids(v)),None)
            if match: merge(match,v); event('DUPLICATE_MERGED')
            else: out.append(v)
        known=[v for v in out if v['status']=='KNOWN']; conflict=attrs[a]['cardinality']=='single' and any(x['value']!=y['value'] and (x.get('size')==y.get('size') or None in (x.get('size'),y.get('size'))) for x in known for y in known)
        if conflict:
            for v in known: v.update(prior_normalized_value=v['value'],value=None,status='REVIEW_REQUIRED'); event('CONFLICT_REVIEW_REQUIRED')
        row.update(values=out,status='KNOWN' if known and not conflict else 'UNKNOWN',reason='Accepted draft evidence' if known and not conflict else 'No unambiguous accepted draft evidence')
    for sku in vendors:
        local=[a for a in rows if a['product_sku']==sku]
        for a in local:
            if attrs[a['attribute_code']]['assessment']!='derived': continue
            a['values']=derive(a['attribute_code'],local,snap['materials']); a['status']='KNOWN' if a['values'] else 'UNKNOWN'
            for v in a['values']:
                v['dependency_value_ids']=sorted(set(v['dependency_value_ids'])); v['evidence']=unique(v['evidence']); v['value_id']=digest(['derived-value-v1',sku,a['attribute_code'],v['value'],v['dependency_value_ids']])
    
    lifecycle=[]
    for q in d['vocabulary_requests']:
        q=copy.deepcopy(q); key=(q['product_sku'],q['attribute_code'],norm(q['original_value'])); dec=decisions[key]; q['review_decision']=dec
        matches=[v for row in rows if (row['product_sku'],row['attribute_code'])==key[:2] for v in row['values'] if norm(v.get('original_value',''))==key[2] and set(q['evidence_ids'])<=ids(v)]
        q['resolution']=dec['action'] if dec['action'] in ('DEFER','REJECT') else 'APPLIED' if matches and all(v['status']=='KNOWN' and v['value']==dec['canonical_code'] for v in matches) else 'EVIDENCE_REVIEW_REQUIRED'
        lifecycle.append(q)
    summary=dict(request_resolutions=dict(Counter(q['resolution'] for q in lifecycle)),assessments=len(rows),statuses=dict(Counter(a['status'] for a in rows)),value_statuses=dict(Counter(v['status'] for a in rows for v in a['values'])),events=dict(Counter(e['action'] for e in events)),llm_calls=0)
    result=dict(stage='STRUCTURED_RECONCILED_V1',status='DRAFT',source_sha256=d['source_sha256'],extraction_sha256=digest(d),approved_vocabulary_sha256=digest(snap),proposed_material_taxonomy=snap['materials'],assessments=rows,vocabulary_review_history=audit,vocabulary_requests=[q for q in lifecycle if q['resolution']=='DEFER'],vocabulary_request_history=lifecycle,summary=summary)
    return snap,result,dict(result_sha256=digest(result),summary=summary,events=events)

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['prepare','reconcile','correct']); p.add_argument('--run-dir',type=Path,required=True); p.add_argument('--snapshot',type=Path,required=True); args=p.parse_args(); load=lambda p:json.loads(p.read_text()); root=args.run_dir
    inputs=[load(root/'structured_extraction_revised.json'),load(args.snapshot),*[load(root/n) for n in ('approved.json','representation.json','representation_report.json','specification_discovery.json')]]
    if args.action=='prepare': outputs={'vocabulary_review.json':worksheet(*inputs)}
    else: outputs=dict(zip(('vocabulary_snapshot_reconciled.json','structured_reconciled.json','structured_reconciliation_report.json'),reconcile(*inputs,load(root/'vocabulary_review.json'))))
    if args.action=='correct': outputs={n.replace('.json','_3b1.json'):obj for n,obj in outputs.items()}
    require(not any((root/n).exists() for n in outputs),'Output already exists')
    for n,obj in outputs.items():
        with (root/n).open('x') as f: json.dump(obj,f,indent=2,ensure_ascii=False)
    print(json.dumps(list(outputs.values())[-1]['summary'],indent=2))
if __name__=='__main__': main()
