"""Offline, conservative H36B reconciliation. No publication or API calls."""
import argparse, copy, json, re
from pathlib import Path
from collections import Counter
from . import h36a,h33b,h32
from .h33 import digest,norm
from .attribute_registry import validate
from .attribute_projection import source_text
from .structured_attribute_extraction import prepare
from .h21_derivation import derive

def require(ok,msg):
    if not ok: raise ValueError(msg)

def approved_snapshot(sources,prior,snapshot,review):
    expected=h36a.run(sources,prior,snapshot); clean=copy.deepcopy(review)
    require(clean['status']=='REVIEWED','Review not finalized')
    clean['status']=expected['status']; clean['summary']=expected['summary']
    require(len(clean['groups'])==len(expected['groups']),'Group count changed')
    for g,e in zip(clean['groups'],expected['groups']): g['decision']=e['decision']
    require(clean==expected,'Immutable worksheet changed')
    snap=copy.deepcopy(snapshot); decisions={}; audit=[]
    for g in review['groups']:
        d=g['decision']; a=g['attribute_code']; action=d['action']; code=d['canonical_code']
        require(action==g['suggestion']['action'] and code==g['suggestion']['canonical_code'] and d['reviewer'] and d['reason'],'Unexpected or incomplete decision')
        if action in ('MAP_TO_EXISTING','APPROVE_NEW_VALUE'):
            require(d['scope']=='GLOBAL','Expected global scope')
            if action=='APPROVE_NEW_VALUE':
                require((a,code,d['family'],d['natural'])==('cover_quilting_materials','POLYETHYLENE','MANUFACTURED_FIBER',False),'Unexpected material definition')
                snap['materials']['materials'].append(dict(code=code,aliases=['Polyethylene'],family=d['family'],natural=False))
            for q in g['requests']:
                raw=q['original_value']; old=h33b.resolve(snap,a,raw)
                require(old in (None,code),'Alias collision')
                entry=dict(attribute=a,vendor=None,alias=norm(raw),code=code)
                if entry not in snap['scoped_aliases']: snap['scoped_aliases'].append(entry)
                require(h33b.resolve(snap,a,raw)==code,'Mapping mismatch')
        else: require(code is None and d['scope'] is None,'Unexpected unresolved mapping')
        for q in g['requests']: decisions[q['request_id']]=d
        audit.append(dict(group_id=g['group_id'],decision=d,request_ids=[q['request_id'] for q in g['requests']]))
    validate(snap['registry'],snap['vocabularies'],snap['materials'])
    snap.update(stage='2B-H.3.6B',version=snapshot['version']+1,parent_sha256=digest(snapshot),source_sha256=expected['source_sha256'],review_sha256=digest(review),audit=audit,prior_audit=snapshot['audit'],summary=dict(Counter(g['decision']['action'] for g in review['groups'])))
    return snap,decisions

def mapping_ok(a,code,v):
    q=norm(' '.join(e['quote'] for e in v['evidence']))
    patterns={'POCKETED':r'individually wrapped coils|pocket coil','INDIVIDUALLY_POCKETED_COILS':r'individually wrapped coils|nested pocketed coil','EURO_TOP':r'\beurotop\b','GRAPHITE_STRIPS':r'graphite strips','PHASE_CHANGE_MATERIAL':r'phase change','POLYETHYLENE':r'polyethylene.*(?:knit )?cover','FOAM_ENCASEMENT':r'foam encased.*edge','PLATFORM':r'compatible with platform bases','ADJUSTABLE':r'compatible with.*adjustable bases'}
    return bool(re.search(patterns[code],q)) and (a!='foundation_requirements' or v['relationship']=='COMPATIBLE')

def coil_scope(v):
    q=norm(' '.join(e['quote'] for e in v['evidence']))
    if re.search(r'micro\s*coil count',q):
        v['component']='MICROCOILS'; v['relationship']='UNSPECIFIED'
    return v

def run(sources,prior,snapshot,review,manifest,rep,report,corpora):
    snap,decisions=approved_snapshot(sources,prior,snapshot,review)
    blocks,links,chunks,app=prepare(manifest,rep,report,corpora)
    rows=[]; events=[]; history=[]; attrs={a['code']:a for a in snap['registry']['attributes']}
    for s in sources:
        for k,obj in [('manifest',manifest),('representation',rep),('report',report)]: require(s['source_sha256'][k]==digest(obj),'Source hash mismatch '+k)
        require(set(s['source_sha256']['semantic'])<=set(map(digest,corpora)),'Semantic hash mismatch')
        rows.extend(copy.deepcopy(s['assessments']))
        history.extend(copy.deepcopy(s['vocabulary_requests']))
    requests={}
    for q in history:
        q['review_decision']=decisions[q['request_id']]; q['resolution']='NOT_MATCHED'
        requests.setdefault((q['product_sku'],q['attribute_code'],norm(q['original_value'])),[]).append(q)
    def event(r,v,action,**kw): events.append(dict(sku=r['product_sku'],attribute=r['attribute_code'],value_id=v.get('value_id'),action=action,**kw))
    for r in rows:
        sku=r['product_sku']; a=r['attribute_code']; require(r['approval_status']=='PENDING_REVIEW','Unexpected approval')
        if attrs[a]['assessment']=='derived': continue
        out=[]
        for v in r['values']:
            require(v['approval_status']=='PENDING_REVIEW','Unexpected value approval')
            ev=v['evidence']; valid=bool(ev) and all(e['id'] in blocks and sku in links[e['id']] and bool(norm(e['quote'])) and norm(e['quote']) in norm(source_text(blocks[e['id']])) for e in ev)
            v['evidence_scope']='MODEL_SPECIFIC' if any(blocks.get(e['id'],{}).get('_scope')=='MODEL' for e in ev) else 'COLLECTION_ONLY'
            if not valid or v['evidence_scope']=='COLLECTION_ONLY':
                event(r,v,'EVIDENCE_REVIEW_REQUIRED',reason='Invalid quote/applicability' if not valid else 'Collection-only evidence')
                if v['status']=='KNOWN': v['prior_normalized_value']=v['value'];v.update(status='REVIEW_REQUIRED',value=None)
            if v['status']=='PENDING_VOCABULARY_APPROVAL':
                qs=requests.get((sku,a,norm(v['original_value'])),[]); require(qs,'Untracked vocabulary candidate')
                d=qs[0]['review_decision']; require(all(q['review_decision']==d for q in qs),'Conflicting decisions')
                v['vocabulary_disposition']=d['action']; resolution=d['action']
                if d['action'] in ('MAP_TO_EXISTING','APPROVE_NEW_VALUE'):
                    if valid and v['evidence_scope']=='MODEL_SPECIFIC' and mapping_ok(a,d['canonical_code'],v):
                        v.update(status='KNOWN',value=d['canonical_code']); resolution='APPLIED'; event(r,v,'VOCABULARY_APPLIED',value=v['value'])
                        if a=='cover_quilting_materials': v.update(material_role='CONSTITUENT',material_subtype='UNKNOWN')
                    else: resolution='EVIDENCE_REVIEW_REQUIRED'; event(r,v,resolution,reason='Approved vocabulary but insufficient fact evidence')
                for q in qs: q['resolution']=resolution
            if v['status']=='KNOWN' and a=='coil_count':
                before=(v['component'],v['relationship']); coil_scope(v)
                if before!=(v['component'],v['relationship']): event(r,v,'COIL_SCOPE_CORRECTED',before=before,after=(v['component'],v['relationship']))
            # Preserve all free text for audit, never expose it as approved technical prose.
            v['free_text_policy']='RESTRICTED_PENDING_CLAIM_REVIEW'
            match=next((w for w in out if w['status']==v['status']=='KNOWN' and w['value']==v['value'] and all(w.get(k)==v.get(k) for k in ('size','applicability','relationship','material_role','material_subtype')) and (w.get('component')==v.get('component') or a=='coil_count' and v['relationship'] in ('TOTAL','PERIMETER')) and h32.ids(w)&h32.ids(v)),None)
            if match: h32.merge(match,v); event(r,v,'DUPLICATE_MERGED',retained=match['value_id'])
            else: out.append(v)
        r['values']=out; known=[v for v in out if v['status']=='KNOWN']; conflict=attrs[a]['cardinality']=='single' and any(v['value']!=w['value'] and (v['size']==w['size'] or None in (v['size'],w['size'])) for v in known for w in known)
        if conflict: events.append(dict(sku=sku,attribute=a,action='CONFLICT_REVIEW_REQUIRED'))
        r['status']='KNOWN' if known and not conflict else 'UNKNOWN'; r['reason']='Accepted draft evidence' if r['status']=='KNOWN' else 'No unambiguous accepted draft evidence'
    for sku in sorted({r['product_sku'] for r in rows}):
        rs=[r for r in rows if r['product_sku']==sku]
        for r in rs:
            if attrs[r['attribute_code']]['assessment']=='derived':
                old=r['values']; r['values']=derive(r['attribute_code'],rs,snap['materials']); r['status']='KNOWN' if r['values'] else 'UNKNOWN';r['reason']='Positive evidence dependencies' if r['values'] else 'No accepted positive dependency'
                for v in r['values']: v['evidence']=h32.unique(v['evidence'])
                if old!=r['values']: events.append(dict(sku=sku,attribute=r['attribute_code'],action='DERIVED_RECOMPUTED'))
    summary=dict(assessments=len(rows),statuses=dict(Counter(r['status'] for r in rows)),request_resolutions=dict(Counter(q['resolution'] for q in history)),events=dict(Counter(e['action'] for e in events)),llm_calls=0)
    result=dict(stage='2B-H.3.6B',status='DRAFT',source_sha256={s['stage']:digest(s) for s in sources},approved_vocabulary_sha256=digest(snap),proposed_material_taxonomy=snap['materials'],assessments=rows,vocabulary_review_history=history,vocabulary_requests=[q for q in history if q['resolution'] not in ('APPLIED','REJECT')],source_audits=[{k:v for k,v in s.items() if k!='assessments'} for s in sources],summary=summary)
    return snap,result,dict(stage=result['stage'],status='DRAFT',result_sha256=digest(result),summary=summary,events=events)

def main():
    p=argparse.ArgumentParser()
    for k in ('prior-review','snapshot','review','manifest','representation','representation-report','output','snapshot-output','report-output'): p.add_argument('--'+k,required=True)
    p.add_argument('--input',nargs=2,required=True);p.add_argument('--semantic',nargs='+',required=True);a=p.parse_args();load=lambda p:json.loads(Path(p).read_text())
    paths=[Path(a.snapshot_output),Path(a.output),Path(a.report_output)];require(len(set(paths))==3 and not any(p.exists() for p in paths),'Output paths must be distinct and new')
    results=run([load(f) for f in a.input],load(a.prior_review),load(a.snapshot),load(a.review),load(a.manifest),load(a.representation),load(a.representation_report),[load(f) for f in a.semantic])
    for path,obj in zip(paths,results):
        with path.open('x') as f: json.dump(obj,f,indent=2,ensure_ascii=False);f.write('\n')
    print(json.dumps(results[1]['summary'],indent=2))
if __name__=='__main__':main()
