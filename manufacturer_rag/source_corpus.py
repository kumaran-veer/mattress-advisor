"""Full corpus draft assembly; no LLM or publication."""
import argparse,json,re,copy
from pathlib import Path
from collections import Counter
from .source_segmentation import run as segment,digest
from .source_reconciliation import run as reconcile,compact

def rows_key(rows):
    return [[compact(str(c)) for c in r] for r in rows if any(str(c).strip() for c in r)]

def run(m,r,a):
    # Reconcile page by page to isolate failures and retain baseline provenance.
    expected={(p['document_id'],p['page']) for p in m['pages'] if p['status']=='APPROVED'}
    actual=[(p['document_id'],p['page']) for p in r['pages']]
    if set(actual)!=expected or len(actual)!=len(expected): raise ValueError('Page inventory mismatch')
    chunks=[]; ledger=[]; events=[]; parents=[]; pages=[]
    blocks={b['evidence_id']:b for p in r['pages'] for b in p['blocks']}
    for p in r['pages']:
        sel={(p['filename'],p['page'])}; base,br=segment(m,r,a,sel); out,rr=reconcile(m,r,a,json.loads(json.dumps(base)),br)
        parents.append(rr['result_sha256']); pages.extend(out['pages']); local=out['chunks']; ls={x['evidence_id']:x for x in out['evidence_ledger']}; events.extend(out['events'])
        # Reject unsafe inherited table selection if multiple tables of either kind exist.
        tables=[b for b in p['blocks'] if 'TABLE' in b['kind']]
        if len(tables)>2 and any(e['action']=='SELECT_CORROBORATED_TABLE' for e in out['events']): raise ValueError('Ambiguous table selection requires review')
        def remove(c,reason):
            local.remove(c); events.append({'action':reason,'old':c['chunk_id']})
        def rekey(c):
            old=c.pop('chunk_id');c['chunk_id']=digest(c);events.append({'action':'UPDATE_CONTEXT','old':old,'new':c['chunk_id']})
        # Exact table equivalence, ignoring entirely blank rows only; one pair per page.
        tc=[c for c in local if c['content_format']=='TABLE']
        if len(tables)==2 and len(tc)==2:
            n=next((c for c in tc if blocks[c['primary_evidence_id']]['kind']=='PDF_TABLE_CANDIDATE'),None);v=next((c for c in tc if blocks[c['primary_evidence_id']]['kind']=='VISUAL_TABLE'),None)
            if n and v and rows_key(n['source_content']['rows'])==rows_key(v['source_content']['rows']):
                remove(n,'EQUIVALENT_TABLE');ls[n['primary_evidence_id']].update(disposition='REDUNDANT_REPRESENTATION',alternate_evidence_ids=[v['primary_evidence_id']])
        pair=[c for c in local if c['content_format']=='TEXT' and ls[c['primary_evidence_id']]['disposition']=='SUPPLEMENTAL' and c['source_content'].strip().upper() in ('AVAILABLE WITH','SPLIT HEAD')]
        if len(pair)==2 and {c['source_content'].strip().upper() for c in pair}=={'AVAILABLE WITH','SPLIT HEAD'}:
            pair.sort(key=lambda c:blocks[c['primary_evidence_id']]['bbox'][1]); c=copy.deepcopy(pair[0]);c['source_parts']=[{'evidence_id':x['primary_evidence_id'],'span':x['source_span']} for x in pair];c['source_content']='\n'.join(x['source_content'] for x in pair);c['source_span']=None;c['assembly_separator']='\n';rekey(c)
            for x in pair: remove(x,'GROUP_LABEL')
            local.append(c)
        for c in local[:]:
            if c['content_format']!='TEXT':continue
            t=c['source_content'].strip(); key=t.upper()
            if key in ('KEY FEATURES','FOAM SPECIFICATIONS'):
                targets=[x for x in local if x is not c and x['section_type']==c['section_type'] and (key!='FOAM SPECIFICATIONS' or x['content_format']=='TABLE')]
                if targets:
                    for x in targets:
                        x.setdefault('context_evidence',[]).append({'evidence_id':c['primary_evidence_id'],'span':c['source_span'],'heading':t});rekey(x)
                    remove(c,'HEADING_CONTEXT')
            elif re.fullmatch(r'(?:SleepCountry\s*)?©[^\n]+',t,re.I):remove(c,'COPYRIGHT_METADATA')
        for l in ls.values():
            e=l['evidence_id'];l['chunk_ids']=[c['chunk_id'] for c in local if c['primary_evidence_id']==e or any(x['evidence_id']==e for x in c.get('source_parts',[])+c.get('context_evidence',[]))]
            if not l['chunk_ids'] and l['disposition']=='PRIMARY':l['disposition']='NON_KNOWLEDGE_METADATA'
        chunks.extend(local);ledger.extend(ls.values())
    if len(ledger)!=len(blocks) or len({l['evidence_id'] for l in ledger})!=len(blocks):raise ValueError('Evidence coverage')
    if len({c['chunk_id'] for c in chunks})!=len(chunks):raise ValueError('Duplicate chunks')
    for c in chunks:
        if c['content_format']=='TEXT':
            parts=c.get('source_parts') or [{'evidence_id':c['primary_evidence_id'],'span':c['source_span']}]
            original=c.get('assembly_separator','').join(blocks[x['evidence_id']]['data']['text'][slice(*x['span'])] for x in parts)
        else:
            d=blocks[c['primary_evidence_id']]['data'];original={'text':d.get('text',''),'rows':d['rows']}
        if original!=c['source_content'] or c['retrieval_content'] is not None or not c['restricted'] or c['approval_status']!='PENDING_REVIEW':raise ValueError('Source or approval integrity')
    exceptions=[{**l,'kind':blocks[l['evidence_id']]['kind'],'bbox':blocks[l['evidence_id']]['bbox'],'source_data':blocks[l['evidence_id']]['data']} for l in ledger if 'REVIEW' in l['disposition']]
    large=[{'chunk_id':c['chunk_id'],'characters':len(json.dumps(c['source_content'],ensure_ascii=False))} for c in chunks if len(json.dumps(c['source_content'],ensure_ascii=False))>3200]
    result=dict(stage='2C.2.3',status='DRAFT',representation_sha256=digest(r),approved_manifest_sha256=digest(m),representation_report_sha256=digest(a),pages=pages,parent_page_sha256=parents,chunks=chunks,evidence_ledger=ledger,events=events,llm_calls=0)
    report=dict(stage=result['stage'],status='REVIEW_REQUIRED',result_sha256=digest(result),pages=len(pages),products=len({s for c in chunks for s in c['candidate_product_skus']}),chunks=len(chunks),evidence_blocks=len(ledger),dispositions=dict(Counter(l['disposition'] for l in ledger)),sections=dict(Counter(c['section_type'] for c in chunks)),exceptions=len(exceptions),large_chunks=large,llm_calls=0)
    return result,report,dict(stage=result['stage'],result_sha256=digest(result),exceptions=exceptions)

def main():
    p=argparse.ArgumentParser()
    for k in ('manifest','representation','representation-report','output','report','exceptions'):p.add_argument('--'+k,required=True)
    a=p.parse_args();paths=[Path(getattr(a,k)) for k in ('output','report','exceptions')]
    if len(set(x.resolve() for x in paths))!=3 or any(x.exists() for x in paths):raise FileExistsError('Output collision')
    vals=run(*(json.loads(Path(getattr(a,k)).read_text()) for k in ('manifest','representation','representation_report')))
    for path,v in zip(paths,vals):
        with path.open('x') as f:json.dump(v,f,ensure_ascii=False,indent=2)
    print(json.dumps(vals[1],indent=2))
if __name__=='__main__':main()
