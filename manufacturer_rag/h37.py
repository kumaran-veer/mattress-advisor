"""Offline finalization of H.3.6B; no knowledge approval or extraction."""
import argparse, copy, hashlib, json
from collections import Counter
from pathlib import Path

def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()

def require(condition, message):
    if not condition:
        raise ValueError(message)

def run(source, snapshot, report, manifest):
    require(source['stage']==report['stage']==snapshot['stage']=='2B-H.3.6B', 'Wrong input stage')
    require(source['status']==report['status']=='DRAFT' and snapshot['status']=='VOCABULARY_APPROVED', 'Wrong input status')
    require(manifest['status']=='APPROVED', 'Manifest not approved')
    require(source['approved_vocabulary_sha256']==digest(snapshot), 'Vocabulary hash mismatch')
    require(report['result_sha256']==digest(source), 'Dataset hash mismatch')
    require(source['summary']==report['summary'], 'Summary mismatch')
    require(source['source_sha256']==snapshot['source_sha256'], 'Source lineage mismatch')
    require(source['proposed_material_taxonomy']==snapshot['materials'], 'Material taxonomy mismatch')
    attrs={a['code']:a for a in snapshot['registry']['attributes']}
    skus={r['product_sku'] for d in manifest['documents'] for r in d['registrations']}
    result=copy.deepcopy(source)
    assessments=result['assessments']
    keys=[(a['product_sku'],a['attribute_code']) for a in assessments]
    require(len(keys)==len(set(keys)) and set(keys)=={(s,c) for s in skus for c in attrs}, 'Incomplete or duplicate assessment matrix')
    index={}; derived=[]; events=[]; counts=Counter()
    for a in assessments:
        s,c=a['product_sku'],a['attribute_code']; spec=attrs[c]
        require(a['approval_status']=='PENDING_REVIEW', 'Assessment approval changed')
        require(a['status']==('KNOWN' if any(v['status']=='KNOWN' for v in a['values']) else 'UNKNOWN'), 'Assessment status mismatch')
        for v in a['values']:
            require(v['approval_status']=='PENDING_REVIEW', 'Value approval changed')
            require(v['status'] in ('KNOWN','PENDING_VOCABULARY_APPROVAL','REVIEW_REQUIRED'), 'Invalid value status')
            require(v.get('evidence') and all(e.get('id') and e.get('quote') for e in v['evidence']), 'Missing evidence reference')
            counts[v['status']]+=1
            if spec['assessment']=='derived':
                require(v['phase']=='DERIVED' and not v.get('value_id'), 'Unexpected derived identity or phase')
                derived.append((s,c,v))
            else:
                i=v.get('value_id'); require(isinstance(i,str) and len(i)==64 and i not in index, 'Missing or duplicate direct ID')
                index[i]=(s,c,v)
    dependency_count=0
    for s,c,v in derived:
        deps=v['dependency_value_ids']
        require(deps and len(deps)==len(set(deps)), 'Missing or duplicate dependencies')
        require(v['status']=='KNOWN', 'Unexpected derived status')
        if attrs[c]['type']=='boolean': require(v['value'] is True, 'Unsupported derived negative')
        for i in deps:
            require(i in index, 'Orphan dependency')
            ds,dc,dv=index[i]
            require(ds==s and dc in attrs[c]['dependencies'] and dv['status']=='KNOWN', 'Invalid dependency scope or status')
            dependency_count+=1
        i=digest(['derived-value-v1',s,c,v['value'],sorted(deps)])
        require(i not in index, 'Derived identifier collision')
        v['value_id']=i; index[i]=(s,c,v)
        events.append({'product_sku':s,'attribute_code':c,'value_id':i})
    statuses=dict(Counter(a['status'] for a in assessments))
    require(statuses==source['summary']['statuses'] and len(keys)==source['summary']['assessments'], 'Assessment totals mismatch')
    history=source['vocabulary_review_history']; resolutions=dict(Counter(r['resolution'] for r in history))
    require(len({r['request_id'] for r in history})==len(history) and resolutions==source['summary']['request_resolutions'], 'Vocabulary history mismatch')
    require(dict(Counter(e['action'] for e in report['events']))==source['summary']['events'], 'Reconciliation event totals mismatch')
    result.update(stage='2B-H.3.7',finalization_status='VALIDATED_DRAFT',parent_dataset_sha256=digest(source),parent_report_sha256=digest(report),finalization_manifest_sha256=digest(manifest))
    summary={'products':len(skus),'attributes':len(attrs),'assessments':len(keys),'statuses':statuses,'value_statuses':dict(counts),'unique_value_ids':len(index),'derived_ids_assigned':len(derived),'dependency_references':dependency_count,'vocabulary_requests_accounted':len(history),'llm_calls':0}
    return result, {'stage':'2B-H.3.7','status':'VALIDATED_DRAFT','result_sha256':digest(result),'approved_vocabulary_sha256':digest(snapshot),'summary':summary,'events':events,'limitations':['Structural validation only; evidence references are checked for presence, not independently verified against PDFs.','Knowledge approval and publication remain pending.']}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('input','snapshot','report','manifest','output','report-output'): p.add_argument('--'+k,required=True,type=Path)
    a=p.parse_args(); paths=[a.output,a.report_output]
    require(len({x.resolve() for x in paths})==2 and not any(x.exists() for x in paths),'Output exists or paths collide')
    result,report=run(*(json.loads(x.read_text(encoding='utf-8')) for x in (a.input,a.snapshot,a.report,a.manifest)))
    for path,obj in zip(paths,(result,report)):
        with path.open('x',encoding='utf-8') as f: json.dump(obj,f,ensure_ascii=False,indent=2); f.write('\n')
    print(json.dumps(report['summary'],indent=2))
if __name__=='__main__': main()
