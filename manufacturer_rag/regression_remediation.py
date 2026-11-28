"""Offline, evidence-bound recovery of previously approved facts into a new run."""
import argparse, copy, json, shutil, fcntl
from pathlib import Path
from collections import Counter
from . import ingestion_pipeline as ip, structured_reconciliation as sr, structured_finalization as sf
from .structured_engine import process, table_pairs, source_text, norm
from .structured_attribute_extraction import prepare
from .structured_context_rules import coil_scope
from .approval import digest

FIELDS=('value','size','applicability','component','relationship','material_role','material_subtype')
def signature(v): return digest([v.get(k) for k in FIELDS])
def facts(d,approved=False):
    return {(a['product_sku'],a['attribute_code'],signature(v)) for a in d['assessments'] for v in a['values'] if v['status']=='KNOWN' and (not approved or v['approval_status']=='APPROVED')}

def repair(inputs,baseline,oldrep,oldreview):
    d,s,m,r,p,c=inputs; blocks,links,vendors,attrs=sr.context(*inputs)
    before=sr.reconcile(*inputs,oldreview)[1]; present=facts(before); result=copy.deepcopy(d)
    rows={(a['product_sku'],a['attribute_code']):a for a in result['assessments']}
    oldblocks={b['evidence_id']:(page,b) for page in oldrep['pages'] for b in page['blocks']}
    _,_,chunks,app=prepare(m,r,p,[c]); events=[]
    sr.require(baseline['status']=='APPROVED_ELIGIBLE_VALUES','Historical approval required')
    for a in baseline['assessments']:
        sku,code=a['product_sku'],a['attribute_code']; key=(sku,code)
        for old in a['values']:
            if old['status']!='KNOWN' or old['approval_status']!='APPROVED': continue
            sig=signature(old); event=dict(sku=sku,attribute=code,historical_value_id=old['value_id'],signature=sig,value=old['value'],size=old.get('size'))
            events.append(event)
            if (*key,sig) in present: event['outcome']='ALREADY_PRESENT'; continue
            if key not in rows or attrs[code]['assessment']=='derived': event['outcome']='RECOMPUTE_OR_REVIEW'; continue
            try:
                candidate=copy.deepcopy(old['original_candidate']); candidate['chunk_ids']=[]; refs=[]
                for e in old['evidence']:
                    page,b=oldblocks[e['id']]; sr.require(sku in page['product_skus'] and page['scope']=='MODEL','Historical scope not model-specific')
                    matches=[i for i,x in blocks.items() if sku in links[i] and x['_scope']=='MODEL' and x['_document']==page['document_id'] and x['_page']==page['page'] and x['kind']==b['kind'] and norm(source_text(x))==norm(source_text(b)) and norm(e['quote']) in norm(source_text(x))]
                    if e['id'] in matches: matches=[e['id']]
                    sr.require(len(matches)==1,'No unique unchanged evidence block'); refs.append(dict(id=matches[0],quote=e['quote']))
                refs=[dict(id=i,quote=next(e['quote'] for e in refs if e['id']==i) if len({e['quote'] for e in refs if e['id']==i})==1 else source_text(blocks[i])) for i in sorted({e['id'] for e in refs})]
                candidate['evidence']=refs
                v,mats=copy.deepcopy([s['vocabularies'],s['materials']])
                for alias in s['scoped_aliases']:
                    if alias['vendor'] not in (None,vendors[sku]): continue
                    at=attrs[alias['attribute']]; es=mats['materials'] if at['vocabulary']=='materials' else v['vocabularies'][at['vocabulary']]
                    next(x for x in es if x['code']==alias['code'])['aliases'].append(alias['alias'])
                # Reuse the existing table validator, only for historically approved total counts.
                bs={i:{**blocks[i],'_coil_table':code=='coil_count' and old.get('relationship')=='TOTAL' and bool(table_pairs(blocks[i]))} for i in {e['id'] for e in refs}}
                vals=process(attrs[code],candidate,bs,{},v,mats,'TARGETED')
                for x in vals:
                    if code=='coil_count' and x['status']=='KNOWN': coil_scope(x)
                match=[x for x in vals if x['status']=='KNOWN' and signature(x)==sig]
                sr.require(len(match)==1,'Historical fact not reproduced by current validator')
                x=match[0]; row=rows[key]
                sr.require(not any(y['status']=='KNOWN' and y['value']!=x['value'] and (y.get('size')==x.get('size') or None in (y.get('size'),x.get('size'))) for y in row['values']) or attrs[code]['cardinality']!='single','Conflicting scalar value')
                x['value_id']=digest(['historical-recovery-v1',sku,code,sig,refs]); x['historical_recovery']=dict(baseline_sha256=digest(baseline),value_id=old['value_id']); x['free_text_policy']='RESTRICTED_PENDING_CLAIM_REVIEW'
                if not any(y['value_id']==x['value_id'] for y in row['values']): row['values'].append(x)
                row['status']='KNOWN'; present.add((*key,sig)); event['outcome']='RECOVERED'
            except (ValueError,KeyError,TypeError,StopIteration) as exc: event.update(outcome='REVIEW_REQUIRED',reason=str(exc))
    result['summary'].update(statuses=dict(Counter(a['status'] for a in result['assessments'])),value_statuses=dict(Counter(v['status'] for a in result['assessments'] for v in a['values'])))
    newinputs=[result,*inputs[1:]]; w=sr.worksheet(*newinputs)
    prior={g['group_id']:g for g in oldreview['groups']}; sr.require(set(prior)=={g['group_id'] for g in w['groups']},'Vocabulary groups changed')
    for g in w['groups']:
        old=prior[g['group_id']]; sr.require(g['requests']==old['requests'],'Vocabulary requests changed'); g['decision']=copy.deepcopy(old['decision'])
    w.update(status='REVIEWED',reviewer=oldreview['reviewer']); final,_=sf.finalize([*newinputs,w]); after=facts(final); historical=facts(baseline,True)
    report=dict(baseline_sha256=digest(baseline),before_matches=len(historical&facts(before)),after_matches=len(historical&after),historical_signatures=len(historical),missing_after=len(historical-after),events=events,outcomes=dict(Counter(e['outcome'] for e in events)),llm_calls=0,database_writes=0)
    return result,w,report

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--run-dir',type=Path,required=True); p.add_argument('--output-run',type=Path,required=True); p.add_argument('--baseline',type=Path,required=True); p.add_argument('--historical-representation',type=Path,required=True); a=p.parse_args()
    with (a.run_dir/'.pipeline.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB); run=ip.Run(a.run_dir); run.check(); sr.require(run.state['completed']==[x for x,_ in ip.STAGES[:9]] and not run.state.get('active') and not run.state.get('publication'),'Expected unpublished checkpoint 3'); sr.require(not a.output_run.exists(),'Output run exists')
        baseline=ip.read(a.baseline); oldrep=ip.read(a.historical_representation)
        sr.require(digest(baseline)==BASELINE_SHA and digest(oldrep)==REP_SHA,'Historical artifact digest mismatch')
        d,w,report=repair(run.inputs(),baseline,oldrep,run.get('vocabulary_review.json'))
        a.output_run.mkdir(parents=True); state=copy.deepcopy(run.state); state['completed']=state['completed'][:6]; keep={'pipeline_manifest.json','pipeline_vocabulary.json','source_review.json'}|{n for _,ns in ip.STAGES[:6] for n in ns if n not in ip.REVIEWS}; state['hashes']={n:h for n,h in state['hashes'].items() if n in keep}
        for n in keep: shutil.copy2(a.run_dir/n,a.output_run/n)
        ip.save(a.output_run/'structured_extraction_revised.json',d); state['hashes']['structured_extraction_revised.json']=digest(d); ip.save(a.output_run/'vocabulary_review.json',w); ip.save(a.output_run/'pipeline_state.json',state); ip.save(a.output_run/'regression_report.json',report)
    fork=ip.Run(a.output_run); print(json.dumps(fork.advance(),indent=2)); print(json.dumps({k:v for k,v in report.items() if k!='events'},indent=2))

BASELINE_SHA='1b0436b7f3a78cfa96ab36afb8472eae9600475e31b56e161ddd42f34c864fb9'
REP_SHA='db2c890442114fb19476d4abdb964e2b16d346bf33a82f3df35841e74f36d895'
if __name__=='__main__': main()
