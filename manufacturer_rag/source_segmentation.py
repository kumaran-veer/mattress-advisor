"""Offline draft segmentation. Unmatched evidence is retained for review, never published."""
import argparse,json,re,hashlib,unicodedata
from collections import Counter
from pathlib import Path

def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def norm(s): return re.sub(r'[^\w]+','',unicodedata.normalize('NFKC',s).casefold().replace('\xad',''))
HEADINGS={'FABRIC/QUILT':'COVER_QUILTING','QUILTING':'COVER_QUILTING','COMFORT LAYERS':'COMFORT_LAYERS','COMFORT LAYERS/UPHOLSTERY':'COMFORT_LAYERS','SUPPORT SYSTEM':'SUPPORT_SYSTEM','COIL SYSTEM':'SUPPORT_SYSTEM','FOUNDATION':'FOUNDATION_COMPATIBILITY','WARRANTY':'WARRANTY_TOLERANCE','KEY FEATURES':'TECHNOLOGY_FEATURES','FOAM SPECIFICATIONS':'FOAM_SPECIFICATIONS','COIL COUNTS':'COIL_SPECIFICATIONS'}
def cell(s): return re.sub(r'\s+', '', unicodedata.normalize('NFKC',str(s)).casefold())
def split(text,aliases):
    start=0; label='OTHER'; heading=None
    for m in re.finditer(r'[^\n]+',text):
        line=m.group().strip(); key=line.upper(); typ=aliases.get(key)
        if not typ:
            if re.match(r'^\d+\s+\D',line) and not re.match(r'^\d+\s+YEAR',key): typ='CONSTRUCTION_LAYERS' if label in ('OTHER','PRODUCT_OVERVIEW','FOUNDATION_COMPATIBILITY') else None
            elif label=='TECHNOLOGY_FEATURES' and key.endswith('(EXCLUSIVE)'): typ='TECHNOLOGY_FEATURES'
            elif 'BODY IMPRESSION TOLERANCE' in key and not 'PROFILE' in key: typ='WARRANTY_TOLERANCE'
            elif key.startswith(('ADJUSTABLE BASE FRIENDLY','FULLY COMPATIBLE','ADJUSTABLE FRIENDLY')): typ='FOUNDATION_COMPATIBILITY'
            elif key.startswith(('CERTIPUR','MADE IN CANADA')): typ='CERTIFICATIONS_ORIGIN'
        if typ:
            if m.start()>start: yield start,m.start(),label,heading
            start=m.start(); label=typ; heading=line
    if start<len(text): yield start,len(text),label,heading

def run(manifest,rep,report,selected=None,aliases=None):
    if manifest.get('status')!='APPROVED' or rep.get('approved_manifest_sha256')!=digest(manifest) or report.get('representation_sha256')!=digest(rep) or report.get('representation_ready') is not True: raise ValueError('Lineage/readiness mismatch')
    aliases={**HEADINGS,**(aliases or {})}; chunks=[]; ledger=[]; pages=[]; seen=set(); found=set()
    approved={(p['document_id'],p['page']):p for p in manifest['pages'] if p['status']=='APPROVED'}
    for p in rep['pages']:
        k=(p['filename'],p['page']); a=approved[(p['document_id'],p['page'])]
        if p['associations']!=a['associations']: raise ValueError('Applicability mismatch')
        if selected and k not in selected: continue
        found.add(k); blocks=p['blocks']; pages.append(k); local=[]
        for b in blocks:
            eid=b['evidence_id']; body={k:v for k,v in b.items() if k not in ('evidence_id','visual_sources')}
            if eid in seen or eid!=digest([p['document_id'],p['page'],body]): raise ValueError('Evidence identity mismatch')
            seen.add(eid)
        visual=[b for b in blocks if b['kind']=='VISUAL_TEXT']; tables=[b for b in blocks if 'TABLE' in b['kind']]
        def emit(b,content,typ,heading,span=None):
            c=dict(document_id=p['document_id'],page=p['page'],filename=p['filename'],section_type=typ,source_heading=heading,source_content=content,content_format='TABLE' if isinstance(content,dict) else 'TEXT',primary_evidence_id=b['evidence_id'],source_span=span,candidate_product_skus=p['product_skus'],applicability_scope=p['scope'],content_classification='UNCLASSIFIED',approval_status='PENDING_REVIEW',retrieval_content=None,restricted=True)
            c['chunk_id']=digest(c); chunks.append(c);local.append(c);return c['chunk_id']
        for b in blocks:
            d=b['data']; t=d.get('text',''); ids=[]; reason='PRIMARY'; matches=[]
            if 'TABLE' in b['kind']:
                rows=d.get('rows',[]); equal=[v for v in tables if v['kind']=='VISUAL_TABLE' and v is not b and [[cell(c) for c in r] for r in v['data']['rows']]==[[cell(c) for c in r] for r in rows]]
                if b['kind']!='VISUAL_TABLE' and equal: reason='MATCHED_ALTERNATE';matches=[v['evidence_id'] for v in equal]
                else:
                    typ='FOAM_SPECIFICATIONS' if 'density' in norm(str(rows[0])) else 'COIL_SPECIFICATIONS' if any('queen' in norm(str(r)) for r in rows) else 'OTHER'
                    ids=[emit(b,{'text':t,'rows':rows},typ,t or None)]
                    if b['kind']!='VISUAL_TABLE' and any(v['kind']=='VISUAL_TABLE' for v in tables): reason='TABLE_CONFLICT_REVIEW'
            elif not t.strip(): reason='EMPTY_REVIEW'
            elif b['kind']=='PDF_TEXT_BLOCK' and visual:
                n=norm(t); matches=[v['evidence_id'] for v in visual if len(n)>=8 and n in norm(v['data']['text'])]
                if len(matches)==1: reason='MATCHED_ALTERNATE'
                else: reason='UNRESOLVED_NATIVE_REVIEW'
            elif b['kind']=='VISUAL_TEXT' and any(v is not b and v['data']['text']==t for v in visual[:visual.index(b)]): reason='POSSIBLE_DUPLICATE_REVIEW'
            else:
                ids=[emit(b,t[s:e],typ,h,[s,e]) for s,e,typ,h in split(t,aliases)]
            ledger.append(dict(document_id=p['document_id'],page=p['page'],evidence_id=b['evidence_id'],disposition=reason,chunk_ids=ids,alternate_evidence_ids=matches))
    if selected and found!=set(selected): raise ValueError('Unknown selected page')
    if len({c['chunk_id'] for c in chunks})!=len(chunks): raise ValueError('Duplicate chunk')
    result=dict(stage='2C.2',status='DRAFT',representation_sha256=digest(rep),approved_manifest_sha256=digest(manifest),representation_report_sha256=digest(report),pages=pages,chunks=chunks,evidence_ledger=ledger,llm_calls=0)
    review=dict(stage='2C.2',status='REVIEW_REQUIRED',result_sha256=digest(result),pages=len(pages),chunks=len(chunks),evidence_blocks=len(ledger),dispositions=dict(Counter(x['disposition'] for x in ledger)),sections=dict(Counter(c['section_type'] for c in chunks)),llm_calls=0,limitations=['Unresolved native evidence remains in ledger and frozen source; not assumed redundant.','No claim classification or final applicability approval.','No semantic completeness guarantee.'])
    return result,review

def main():
    p=argparse.ArgumentParser();
    for x in ('manifest','representation','representation-report','output','report'): p.add_argument('--'+x,required=True)
    p.add_argument('--page',nargs=2,action='append');p.add_argument('--heading-aliases');a=p.parse_args();load=lambda f:json.loads(Path(f).read_text());
    result,review=run(load(a.manifest),load(a.representation),load(a.representation_report),{(f,int(n)) for f,n in a.page} if a.page else None,load(a.heading_aliases) if a.heading_aliases else None)
    if Path(a.output).exists() or Path(a.report).exists(): raise FileExistsError('Output exists')
    for f,v in ((a.output,result),(a.report,review)):
        with open(f,'x') as out: json.dump(v,out,ensure_ascii=False,indent=2)
    print(json.dumps(review,indent=2))
if __name__=='__main__': main()
