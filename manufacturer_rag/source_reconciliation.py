"""Conservative offline reconciliation of a frozen segmentation pilot."""
import argparse, copy, json, re, unicodedata
from collections import Counter
from pathlib import Path
from .source_segmentation import digest, run as segment

def compact(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',s).casefold().replace('\xad',''))
def text(b): return b['data'].get('text','')
def lines(s): return [x.strip() for x in s.splitlines() if x.strip()]
def run(manifest,rep,report,pilot,pilot_report):
    baseline, audit=segment(manifest,rep,report,{tuple(x) for x in pilot['pages']})
    if digest(baseline)!=digest(pilot) or audit!=pilot_report: raise ValueError('Pilot replay mismatch')
    out=copy.deepcopy(pilot); chunks=out['chunks']; ledger={x['evidence_id']:x for x in out['evidence_ledger']}; events=[]
    def mark(e,kind,targets=(),reason=''):
        l=ledger[e]; l['disposition']=kind; l['alternate_evidence_ids']=list(dict.fromkeys(targets)); l['reason']=reason
    def emit(template,b,typ,content=None,span=None):
        c=copy.deepcopy(template); c.pop('chunk_id'); c.update(primary_evidence_id=b['evidence_id'],section_type=typ,source_content=text(b) if content is None else content,source_span=[0,len(text(b))] if span is None else span,content_format='TEXT',source_heading=None); c['chunk_id']=digest(c); chunks.append(c); return c
    for p in rep['pages']:
        if [p['filename'],p['page']] not in pilot['pages']: continue
        bs={b['evidence_id']:b for b in p['blocks']}; local=[c for c in chunks if c['primary_evidence_id'] in bs]; native=[b for b in bs.values() if b['kind']=='PDF_TEXT_BLOCK']; template=local[0]
        # Replace truncated bullet list only when the complete ordered prefix is unique.
        for c in local[:]:
            if c['content_format']!='TEXT' or not c['source_heading']: continue
            body=c['source_content'].split('\n',1)[-1]; prefix=compact(body)
            if body.count('•')<2: continue
            candidates=[b for b in native if compact(text(b)).startswith(prefix) and len(compact(text(b)))>len(prefix)]
            if len(candidates)==1 and ledger[candidates[0]['evidence_id']]['disposition']=='UNRESOLVED_NATIVE_REVIEW':
                b=candidates[0]; new=emit(c,b,c['section_type']); new.pop('chunk_id'); new['source_heading']=c['source_heading']; new['chunk_id']=digest(new); chunks.remove(c); local.remove(c); local.append(new); mark(c['primary_evidence_id'],'SUPERSEDED_INCOMPLETE',[b['evidence_id']],'Ordered bullet prefix'); mark(b['evidence_id'],'PRIMARY',[],'Complete ordered native list'); events.append({'action':'REPLACE_INCOMPLETE','old':c['chunk_id'],'new':new['chunk_id']})
        # Select visual table only if every row has a distinct native text corroboration.
        for c in local[:]:
            if c['content_format']!='TABLE' or bs[c['primary_evidence_id']]['kind']!='VISUAL_TABLE': continue
            rows=c['source_content']['rows']; matches=[]
            for row in rows:
                m=[b['evidence_id'] for b in native if compact(text(b))==compact(''.join(row))]; matches.append(m)
            if all(len(m)==1 for m in matches) and len({m[0] for m in matches})==len(rows):
                for old in local[:]:
                    if old['content_format']=='TABLE' and old['section_type']==c['section_type'] and ledger[old['primary_evidence_id']]['disposition']=='TABLE_CONFLICT_REVIEW' and len(old['source_content']['rows'])==len(rows):
                        chunks.remove(old);local.remove(old);mark(old['primary_evidence_id'],'REDUNDANT_REPRESENTATION',[c['primary_evidence_id']],'Malformed table superseded by row-corroborated visual table');events.append({'action':'SELECT_CORROBORATED_TABLE','old':old['chunk_id'],'new':c['chunk_id']})
                for m in matches: mark(m[0],'SUPPORTING',[c['primary_evidence_id']],'Exact row match including numeric punctuation')
        # Supplemental paired label, with explicit geometry check.
        for b in native:
            if text(b).strip().upper()!='AVAILABLE WITH': continue
            a=b['bbox']; candidates=[v for v in native if text(v).strip().upper()=='SPLIT HEAD' and abs((v['bbox'][0]+v['bbox'][2])-(a[0]+a[2]))<20 and 0<v['bbox'][1]-a[1]<15]
            if len(candidates)==1:
                for v in [b,candidates[0]]:
                    new=emit(template,v,'FOUNDATION_COMPATIBILITY');local.append(new);mark(v['evidence_id'],'SUPPLEMENTAL',[],'Adjacent split-head label; interpretation pending');events.append({'action':'SUPPLEMENT','new':new['chunk_id']})
        for b in bs.values():
            e=b['evidence_id']; l=ledger[e]; t=text(b).strip()
            if l['disposition'] not in ('UNRESOLVED_NATIVE_REVIEW','POSSIBLE_DUPLICATE_REVIEW'): continue
            targets=[c['primary_evidence_id'] for c in local if c['content_format']=='TEXT' and compact(t) and (compact(t)==compact(c['source_content']) or any(compact(t)==compact(x) for x in lines(c['source_content'])))]
            if targets: mark(e,'SUPPORTING',targets,'Exact full line match');continue
            if len(lines(t))>1:
                targets=[]
                for line in lines(t):
                    m=[c['primary_evidence_id'] for c in local if c['content_format']=='TEXT' and any(compact(line)==compact(x) for x in lines(c['source_content']))]
                    if not m: break
                    targets+=m
                else: mark(e,'SUPPORTING',targets,'All lines matched');continue
            # Single glyphs and diagram numbers are not automatically discarded.
            mark(e,'UNRESOLVED_REVIEW',[],'Insufficient correspondence; retained in frozen evidence')
        for c in local:
            if c not in chunks or c['content_format']!='TEXT': continue
            t=c['source_content'].strip(); typ=c['section_type']
            if typ=='OTHER':
                if re.fullmatch(r'\d+ YEAR WARRANTY',t,re.I): typ='WARRANTY_TOLERANCE'
                elif t.startswith('•') and t.count('•')>=2: typ='CONSTRUCTION_LAYERS'
                elif re.search(r'\b(profile|mattress height|firm|plush|hybrid)\b',t,re.I): typ='PRODUCT_OVERVIEW'
            if typ!=c['section_type']:
                old=c['chunk_id'];c['section_type']=typ;c.pop('chunk_id');c['chunk_id']=digest(c);events.append({'action':'RELABEL','old':old,'new':c['chunk_id']})
    # Rebuild links, preserving source-only references for excluded evidence.
    for l in ledger.values(): l['chunk_ids']=[c['chunk_id'] for c in chunks if c['primary_evidence_id']==l['evidence_id']]
    if len({c['chunk_id'] for c in chunks})!=len(chunks): raise ValueError('Duplicate chunks')
    out.update(stage='2C.2.1',pilot_sha256=digest(pilot),events=events)
    review=dict(stage=out['stage'],status='REVIEW_REQUIRED',result_sha256=digest(out),pages=len(out['pages']),chunks=len(chunks),evidence_blocks=len(ledger),dispositions=dict(Counter(l['disposition'] for l in ledger.values())),sections=dict(Counter(c['section_type'] for c in chunks)),events=events,llm_calls=0)
    return out,review

def main():
    p=argparse.ArgumentParser()
    for x in ('manifest','representation','representation-report','pilot','pilot-report','output','report'): p.add_argument('--'+x,required=True)
    a=p.parse_args(); load=lambda f:json.loads(Path(f).read_text()); result,review=run(*(load(getattr(a,x)) for x in ('manifest','representation','representation_report','pilot','pilot_report')))
    if Path(a.output).exists() or Path(a.report).exists(): raise FileExistsError('Output exists')
    for f,v in [(a.output,result),(a.report,review)]:
        with open(f,'x') as h: json.dump(v,h,ensure_ascii=False,indent=2)
    print(json.dumps(review,indent=2))
if __name__=='__main__': main()
