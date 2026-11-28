"""H.2.1B draft pipeline, with shared replay/live candidate processing."""
import argparse, copy, json, re
from collections import Counter
from pathlib import Path
from .structured_attribute_extraction import prepare, load, BENCHMARK
from .attribute_registry import load_registry, resolve, validate
from .vocabulary_approval import digest
from .h21_derivation import derive
from .h21_projection import project, norm, source_text, SIZES
from .targeted_attribute_extraction import obj, arr, S, RULES
MATERIALS={'comfort_layer_materials','support_core_materials','cover_quilting_materials'}
ROLES=['BASE_MATERIAL','INFUSION','ADDITIVE','CONSTITUENT','BACKING','UNKNOWN']
SUBTYPES=['NATURAL','SYNTHETIC','BLENDED','UNKNOWN']
def enum(xs): return {'type':'string','enum':sorted(xs)}
SCHEMA=obj(assessments=arr(obj(attribute_code=S,candidates=arr(obj(raw_value=S,unit=S,size={'type':['string','null'],'enum':[None,*sorted(SIZES-{'MODEL_WIDE'})]},applicability=enum(['MODEL_WIDE','SIZE_SPECIFIC','UNKNOWN']),component=S,relationship=S,qualification=S,material_role=enum(ROLES),material_subtype=enum(SUBTYPES),evidence=arr(obj(id=S,quote=S)),chunk_ids=arr(S))),reason=S)))
def registry_draft(reg):
    r,v,m=copy.deepcopy(reg)
    for code,family in [('LATEX','LATEX'),('GRAPHITE','CARBON'),('COPPER','METAL'),('FOAM','FOAM')]:
        if not any(x['code']==code for x in m['materials']): m['materials'].append(dict(code=code,aliases=[code],family=family,natural=None))
    m['version']+=1
    validate(r,v,m); return r,v,m

def request(ask,p,attrs,bs,cs,phase,m,v):
    prompt=RULES.replace('Size MODEL_WIDE or TWIN/TWIN_XL/FULL/QUEEN/KING/CALIFORNIA_KING; preserve size/count scope.','')+'''\nReturn one candidate per constituent or physical feature. raw_value is an explicit source term, not a whole branded description; qualification retains full description. For latex use raw_value latex and material_subtype only if explicitly supported. For graphite/copper infusions use separate candidates. For cooling features cite infusion context. For foundation use actual foundation type, never true. For non-materials use UNKNOWN material_role/subtype. Set applicability MODEL_WIDE with size null, SIZE_SPECIFIC with canonical size, or UNKNOWN with size null. Never assume scope for size-specific counts. Quote source literally. For projection cite chunks; targeted cite source directly with empty chunk_ids. Do not infer absence. New terms must be explicit source terms.''' 
    payload=dict(product=p,attributes=attrs,materials=m['materials'],vocabularies={a['vocabulary']:v['vocabularies'][a['vocabulary']] for a in attrs if a['vocabulary'] not in (None,'materials')},source=[dict(id=i,text=source_text(b),scope=b['_scope']) for i,b in bs.items()],chunks=[dict(id=i,**c['unit']) for i,c in cs.items()])
    return ask(prompt+'\n'+json.dumps(payload,ensure_ascii=False),SCHEMA)

def contains(term,text): return bool(re.search(r'(?<!\w)'+re.escape(norm(term.replace('™',' ').replace('®',' ')))+r'(?!\w)',norm(text.replace('™',' ').replace('®',' '))))
def candidates(a,c,m,legacy):
    raw=c['raw_value']; s=norm(raw); code=a['code']; q=' '.join(e['quote'] for e in c['evidence']); out=[]
    def add(term,canonical,role='UNKNOWN',subtype='UNKNOWN'): out.append((term,canonical,role,subtype))
    if code in MATERIALS:
        # Longest approved aliases first; avoid overlapping generic foam/latex matches.
        matches=[]
        for e in m['materials']:
            for alias in e['aliases']:
                for hit in re.finditer(r'(?<!\w)'+re.escape(norm(alias))+r'(?!\w)',s): matches.append((hit.start(),hit.end(),e['code'],hit.group()))
        used=set()
        for start,end,canonical,term in sorted(matches,key=lambda x:(-(x[1]-x[0]),x[0],x[2])):
            if used.intersection(range(start,end)): continue
            used.update(range(start,end)); subtype='UNKNOWN'
            if canonical in {'NATURAL_LATEX','SYNTHETIC_LATEX','BLENDED_LATEX','LATEX_UNSPECIFIED','LATEX'}:
                subtype=canonical.split('_')[0] if canonical in {'NATURAL_LATEX','SYNTHETIC_LATEX','BLENDED_LATEX'} else c.get('material_subtype','UNKNOWN'); canonical='LATEX'
                if subtype!='UNKNOWN' and not contains(subtype+' latex',q): subtype='UNKNOWN'
            role=c.get('material_role','UNKNOWN')
            role='INFUSION' if canonical in {'GRAPHITE','COPPER','GEL'} and 'infused' in norm(q) else 'BACKING' if canonical=='COTTON' and 'backing' in norm(q) else 'BASE_MATERIAL' if canonical=='LATEX' or 'FOAM' in canonical else 'CONSTITUENT'
            if canonical=='LATEX' and re.search(r'\blatex infused\b',norm(q)): role='INFUSION'
            if canonical=='GEL' and re.search(r'\blatex infused\b.*\bgel foam\b',norm(q)): role='CONSTITUENT'
            if role=='INFUSION' and not re.search(r'\binfus\w*\b',norm(q)): raise ValueError('Infusion role unsupported')
            add(term,canonical,role,subtype)
        if 'seacell' in s: add('seacell','seacell')
    elif code=='coil_system_type' and contains('pocketed',s): add('pocketed','POCKETED')
    elif code=='cooling_construction_features' and 'infus' in norm(q):
        for term in ('graphite','copper','gel'):
            if contains(term,s) and not (term=='gel' and re.search(r'\blatex infused\b.*\bgel foam\b',norm(q))): add(term,term.upper()+'_INFUSION')
    elif code=='foundation_requirements':
        if s=='true':
            if 'applicability' not in c and c['relationship']=='COMPATIBLE' and 'adjustable base' in norm(q): add('adjustable','ADJUSTABLE')
            else: raise ValueError('Foundation type required')
        elif s=='wood foundation': add('wood','WOOD')
        elif s=='adjustable base': add('adjustable','ADJUSTABLE')
    return out or [(raw,raw,'UNKNOWN','UNKNOWN')]

def table_pairs(block):
    if 'TABLE' not in block['kind']: return {}
    rows=block['data'].get('normalized_rows',block['data'].get('rows',[]))
    if len(rows)!=2 or len(rows[0])!=len(rows[1]) or len(rows[0])<2: return {}
    aliases={'twin':'TWIN','twinxl':'TWIN_XL','twin xl':'TWIN_XL','double':'FULL','full':'FULL','queen':'QUEEN','king':'KING','california king':'CALIFORNIA_KING'}
    sizes=[aliases.get(norm(str(x))) for x in rows[0]]
    nums=[str(x).replace(',','').strip() for x in rows[1]]
    if None in sizes or len(set(sizes))!=len(sizes) or not all(re.fullmatch(r'[0-9]+',x) for x in nums): return {}
    return dict(zip(sizes,map(int,nums)))

def table_count_supported(c,bs):
    if c['relationship']!='TOTAL' or not re.fullmatch(r'[0-9]+',c['raw_value'].replace(',','')): return False
    return any(b.get('_coil_table') and norm(e['quote'])==norm(source_text(b)) and table_pairs(b).get(c['size'])==int(c['raw_value'].replace(',','')) for e in c['evidence'] if (b:=bs.get(e['id'])) is not None)

def process(a,c,bs,cs,v,m,phase,legacy=False):
    c=copy.deepcopy(c); code=a['code']; original=copy.deepcopy(c)
    # Only repair a quote using an explicit size/count pair in the cited block.
    for e in c['evidence']:
        if e['id'] not in bs: raise ValueError('Evidence outside applicable source')
        text=source_text(bs[e['id']])
        if norm(e['quote']) not in norm(text) and code=='coil_count' and c.get('size') in SIZES-{'MODEL_WIDE'}:
            pair=r'(?<!\w)'+re.escape(c['size'].replace('_',' ').lower())+r'\s+'+re.escape(c['raw_value'].replace(',',''))+r'(?!\d)'
            if re.search(pair,norm(text).replace(',','')) and 'perimeter coil count' in norm(text) and c['relationship']=='PERIMETER': e['quote']=text
    q=' '.join(e['quote'] for e in c['evidence'])
    if phase=='PROJECTION' and not c['chunk_ids']:
        ids={e['id'] for e in c['evidence']}
        c['chunk_ids']=sorted(i for i,ch in cs.items() if ids.intersection(ch['unit']['evidence_ids']))
    if code=='coil_count' and c.get('size') in SIZES-{'MODEL_WIDE'}:
        pair=r'(?<!\w)'+re.escape(c['size'].replace('_',' ').lower())+r'\s+'+re.escape(c['raw_value'].replace(',',''))+r'(?!\d)'
        if not re.search(pair,norm(q).replace(',','')) and not table_count_supported(c,bs): raise ValueError('Size/count pair not established')
    if code=='foundation_requirements' and 'wood foundation' in norm(q) and c['relationship'] in {'COMPATIBLE','OFFERED'}:
        c['relationship']='OFFERED'
        c['qualification']='Wood foundation listed; inclusion and requirement not established'
    if c['component'] and 'component' not in a['scopes'] and code in {'cooling_construction_features','adjustable_base_compatible','foundation_requirements','motion_isolation_features','edge_support_construction'}: c['component']=''

    if 'applicability' not in c:
        size=c['size']; applicability='MODEL_WIDE' if size=='MODEL_WIDE' else 'SIZE_SPECIFIC' if size in SIZES else 'UNKNOWN'
        if not size and 'size' not in a['scopes'] and not re.search(r'\b(twin|queen|king|full size)\b',norm(q)): applicability='MODEL_WIDE'
        size=None if applicability!='SIZE_SPECIFIC' else size
    else: size=c['size']; applicability=c['applicability']
    if applicability=='UNKNOWN': raise ValueError('Unresolved size applicability')
    if (applicability=='MODEL_WIDE' and size is not None) or (applicability=='SIZE_SPECIFIC' and size not in SIZES-{'MODEL_WIDE'}): raise ValueError('Invalid size applicability')
    if a['type']=='boolean' and norm(c['raw_value'])=='false': raise ValueError('Negative assertion requires separate review')
    if code=='coil_count' and applicability!='SIZE_SPECIFIC': raise ValueError('Count size unresolved')
    if applicability=='SIZE_SPECIFIC' and not contains(size.replace('_',' '),q) and not (code=='coil_count' and table_count_supported(c,bs)): raise ValueError('Size absent from quote')
    if code=='construction_type' and 'pocketed coil' in norm(c['raw_value']): raise ValueError('Coil type does not establish construction type')
    if code=='top_style' and 'tufted' in norm(c['raw_value']): raise ValueError('Tufting does not establish top style')
    if code=='cooling_construction_features' and 'gel' in norm(c['raw_value']) and re.search(r'\blatex infused\b.*\bgel foam\b',norm(q)): raise ValueError('Gel infusion not established')
    result=[]
    for term,canonical,role,subtype in candidates(a,c,m,legacy):
        if a['vocabulary'] and not contains(term,q): raise ValueError('Source term absent from quote')
        cc={**c,'raw_value':term,'size':size or 'MODEL_WIDE'}
        val=project(a,cc,bs,cs,v,m,phase)
        if a['vocabulary']:
            entries=m['materials'] if a['vocabulary']=='materials' else v['vocabularies'][a['vocabulary']]
            rr=resolve(entries,canonical); val.update(status='KNOWN' if rr['status']=='RECOGNIZED' else rr['status'],value=rr['value'])
            if val['status']=='KNOWN': val.pop('original_value',None)
            else: val['original_value']=term
        val.update(source_description=c['qualification'] or c['raw_value'],applicability=applicability,size=size,material_role=role,material_subtype=subtype)
        if val['status']=='KNOWN':
            if code=='certifications' and val['value']=='CERTIPUR_US':
                val['relationship']='UNSPECIFIED'; val['source_description']='Manufacturer certification declaration; scope and independent verification unspecified'
            if code in {'cooling_construction_features','edge_support_construction','motion_isolation_features'}:
                val['source_description']=str(val['value'])
        val['original_candidate']=original
        val['source_component']=original.get('component','')
        val['chunk_link_method']='EVIDENCE_BLOCK_ASSOCIATION' if phase=='PROJECTION' and not original['chunk_ids'] else 'SUPPLIED' if phase=='PROJECTION' else 'DIRECT_SOURCE'
        val['normalization_notes']=[k for k in ('evidence','chunk_ids','relationship','component') if original.get(k)!=c.get(k)]
        if original.get('material_subtype') not in (None,'UNKNOWN',subtype): val['normalization_notes'].append('Unsupported or inapplicable subtype removed')
        if code=='coil_count' and table_count_supported(c,bs): val['normalization_notes'].append('Table column association validated')
        if code in MATERIALS and role!=original.get('material_role'): val['normalization_notes'].append('Material role normalized')
        result.append(val)
    return result

def run(manifest,rep,report,corpora,base,ask,skus,snapshot):
    old=None
    r,v,m=copy.deepcopy([snapshot[k] for k in ("registry","vocabularies","materials")]); blocks,links,chunks,app=prepare(manifest,rep,report,corpora); products={p['product_sku']:p for p in rep['products']}; direct=[a for a in r['attributes'] if a['assessment']=='direct']; attrs={a['code']:a for a in direct}
    lineage=dict(manifest=digest(manifest),representation=digest(rep),report=digest(report),semantic=[digest(c) for c in corpora],registry=digest(list(base)))
    if old and (old['source_sha256']!=lineage or len(old['calls'])!=len(old['audit'])): raise ValueError('Replay lineage/audit mismatch')
    assessments=[]; issues=[]; requests={}; calls=[]; audit=[]
    vendors={p['product_sku']:d['vendor_id'] for d in manifest['documents'] for p in d['registrations']}
    for sku in skus:
        v=copy.deepcopy(snapshot['vocabularies'])
        for alias in snapshot['scoped_aliases']:
            if alias['vendor'] not in (None,vendors[sku]): continue
            a=attrs[alias['attribute']]; entries=v['vocabularies'][a['vocabulary']]
            next(e for e in entries if e['code']==alias['code'])['aliases'].append(alias['alias'])
        bs={i:b for i,b in blocks.items() if sku in links[i]}; cs={i:c for i,c in chunks.items() if sku in app.get(i,set()) and c['unit']['claim_type']=='TECHNICAL_SPECIFICATION' and not c['issues']}; coil_tables={i for ch in cs.values() if ch['unit']['attribute']=='COIL_COUNT' for i in ch['unit']['evidence_ids']}; bs={i:{**b,'_coil_table':i in coil_tables} for i,b in bs.items()}; pb={i:bs[i] for c in cs.values() for i in c['unit']['evidence_ids']}; rows={code:dict(product_sku=sku,attribute_code=code,values=[],status='UNKNOWN',approval_status='PENDING_REVIEW',reason='No accepted candidate',collection_completeness='UNKNOWN' if a['cardinality']=='multiple' else None) for code,a in attrs.items()}
        for phase in ('PROJECTION','TARGETED'):
            evidence=pb if phase=='PROJECTION' else bs; cc=cs if phase=='PROJECTION' else {}
            if old: batches=[(c['attributes'],a) for c,a in zip(old['calls'],old['audit']) if c['sku']==sku and c['phase']==phase and c['status']=='OK']
            else:
                codes=[k for k,a in attrs.items() if phase=='PROJECTION' or rows[k]['status']!='KNOWN' or a['cardinality']=='multiple']; batches=[(codes[i:i+4],None) for i in range(0,len(codes),4)] if phase!='PROJECTION' or cs else []
            for codes,record in batches:
                call=dict(sku=sku,phase=phase,attributes=codes); calls.append(call)
                try:
                    if old:
                        if record['finish_reason']!='stop' or record.get('refusal'): raise ValueError('Incomplete replay')
                        response=json.loads(record['raw'])
                    else: response=request(ask,products[sku],[attrs[k] for k in codes],evidence,cc,phase,m,v)
                    items=response['assessments']; audit.append(response)
                    if sorted(x['attribute_code'] for x in items)!=sorted(codes): raise ValueError('Incomplete batch')
                    call['status']='OK'
                except Exception as exc: call.update(status='FAILED',error=str(exc)); continue
                for item in items:
                    code=item['attribute_code']; row=rows[code]; a=attrs[code]
                    for c in item['candidates']:
                        try: values=process(a,c,evidence,cc,v,m,phase,bool(old))
                        except (ValueError,KeyError,TypeError) as exc: issues.append(dict(sku=sku,attribute_code=code,error=str(exc),candidate=c)); continue
                        for val in values:
                            sig=digest([sku,code,val['value'],val['raw_value'] if val['value'] is None else None,val['size'],val['component'],val['relationship'],val['material_role'],val['material_subtype'],val['source_description']]); val['value_id']=sig
                            if any(x['value_id']==sig for x in row['values']):
                                from .h32 import merge
                                merge(next(x for x in row['values'] if x['value_id']==sig),val); continue
                            row['values'].append(val)
                            if val['status']=='PENDING_VOCABULARY_APPROVAL':
                                key=digest([sku,code,norm(val['original_value'])]); req=requests.setdefault(key,dict(request_id=key,base_sha256=digest([r,v,m]),attribute_code=code,original_value=val['original_value'],product_sku=sku,evidence_ids=[],reason='Unrecognized source term',candidate=val)); req['evidence_ids']=sorted(set(req['evidence_ids']+[e['id'] for e in val['evidence']]))
                    known=[x for x in row['values'] if x['status']=='KNOWN']; conflict=a['cardinality']=='single' and any(x['component']==y['component'] and (x['size']==y['size'] or None in (x['size'],y['size'])) and x['value']!=y['value'] for x in known for y in known)
                    row['status']='KNOWN' if known and not conflict else 'UNKNOWN'; row['reason']='Conflicting candidates' if conflict else 'Accepted draft evidence' if known else 'No accepted candidate; see diagnostics' if item['candidates'] else 'No candidate returned'
        local=list(rows.values()); assessments.extend(local)
        for a in r['attributes']:
            if a['assessment']=='derived':
                vals=derive(a['code'],local,m); assessments.append(dict(product_sku=sku,attribute_code=a['code'],values=vals,status='KNOWN' if vals else 'UNKNOWN',approval_status='PENDING_REVIEW'))
    return dict(stage='2B-H.3.1',status='DRAFT',source_sha256=lineage,draft_registry_sha256=digest([r,v,m]),proposed_material_taxonomy=m,assessments=assessments,issues=issues,vocabulary_requests=list(requests.values()),calls=calls,parsed_responses=audit,summary=dict(assessments=len(assessments),statuses=dict(Counter(x['status'] for x in assessments)),issues=len(issues),vocabulary_requests=len(requests),failed_calls=sum(c['status']=='FAILED' for c in calls),replayed_calls=len(calls) if old else 0,llm_calls=0 if old else len(calls)))

def benchmark_summary(result):
    rows=result['assessments']; calls=result['calls']; audit=result.get('audit',[])
    out={}
    for sku in sorted({r['product_sku'] for r in rows}):
        local=[r for r in rows if r['product_sku']==sku]; phases={}
        for phase in ('PROJECTION','TARGETED'):
            indices=[i for i,c in enumerate(calls) if c['sku']==sku and c['phase']==phase]
            usage=[audit[i].get('usage') for i in indices if i<len(audit)] if len(audit)==len(calls) else []
            phases[phase]={'calls':len(indices),'failed':sum(calls[i]['status']=='FAILED' for i in indices),'tokens':sum(u['total_tokens'] for u in usage) if len(usage)==len(indices) and all(u and 'total_tokens' in u for u in usage) else None}
        known=[r for r in local if r['status']=='KNOWN']
        direct=[r for r in known if any(v.get('phase') in phases for v in r['values'])]
        phases['TARGETED']['additional_known_attributes']=[r['attribute_code'] for r in direct if not any(v.get('phase')=='PROJECTION' and v['status']=='KNOWN' for v in r['values'])]
        out[sku]={'assessments':len(local),'known':len(known),'unknown':len(local)-len(known),'phases':phases}
    return out


def compare(baseline,live):
    def facts(r):
        return {json.dumps([v.get(k) for k in ('value','size','relationship','material_role','material_subtype','applicability')],sort_keys=True):v for v in r['values'] if v['status']=='KNOWN'} if r['status']=='KNOWN' else {}
    before={(r['product_sku'],r['attribute_code']):r for r in baseline['assessments']}; after={(r['product_sku'],r['attribute_code']):r for r in live['assessments']}
    if before.keys()!=after.keys(): raise ValueError('Assessment scope mismatch')
    out=[]
    for k,a in before.items():
        b=after[k]; x,y=facts(a),facts(b); gain=y.keys()-x.keys(); loss=x.keys()-y.keys()
        status='NEW_KNOWN' if not x and y else 'LOST_KNOWN' if x and not y else 'VALUE_CHANGED' if gain and loss else 'PARTIAL_GAIN' if gain else 'PARTIAL_LOSS' if loss else 'EVIDENCE_CHANGED' if any(x[i]['evidence']!=y[i]['evidence'] for i in x) else 'UNCHANGED'
        out.append(dict(sku=k[0],attribute=k[1],classification=status,gained=[y[i] for i in sorted(gain)],lost=[x[i] for i in sorted(loss)]))
    return dict(counts=dict(Counter(r['classification'] for r in out)),differences=out)

def main():
    import time
    from . import h32,h33b
    p=argparse.ArgumentParser()
    for k in ('manifest','representation','representation-report','config','input','snapshot','review','taxonomy-decision','baseline','output','llm-model'): p.add_argument('--'+k,required=True)
    p.add_argument('--semantic',nargs='+',required=True); a=p.parse_args()
    if Path(a.output).exists(): raise FileExistsError(a.output)
    manifest=load(a.manifest); base=load_registry(a.config); snapshot=load(a.snapshot); baseline=load(a.baseline)
    if h33b.run(load(a.input),load(a.review),manifest,base,load(a.taxonomy_decision))!=snapshot: raise ValueError('Snapshot does not reproduce')
    rep=load(a.representation); report=load(a.representation_report); corpora=[load(x) for x in a.semantic]
    lineage=dict(manifest=digest(manifest),representation=digest(rep),report=digest(report),semantic=[digest(c) for c in corpora],registry=digest(list(base)))
    if baseline['stage']!='2B-H.3.4' or baseline['source_sha256']!=lineage or baseline['approved_vocabulary_sha256']!=digest(snapshot): raise ValueError('Baseline lineage mismatch')
    from openai import OpenAI
    client=OpenAI(); audit=[]
    def ask(prompt,schema):
        start=time.monotonic(); record=dict(raw=None,finish_reason=None,refusal=None,usage=None); audit.append(record)
        try:
            response=client.chat.completions.create(model=a.llm_model,temperature=0,messages=[dict(role='user',content=prompt)],response_format=dict(type='json_schema',json_schema=dict(name='h35_assessment',strict=True,schema=schema)))
            c=response.choices[0]; record.update(raw=c.message.content,finish_reason=c.finish_reason,refusal=c.message.refusal,usage=response.usage.model_dump() if response.usage else None)
            if c.finish_reason!='stop' or c.message.refusal: raise ValueError('Incomplete/refused response')
            return json.loads(c.message.content)
        finally: record['latency_seconds']=time.monotonic()-start
    raw=run(manifest,rep,report,corpora,base,ask,sorted({r['product_sku'] for r in baseline['assessments']}),snapshot)
    result=h32.run(raw); result.update(stage='2B-H.3.5A',audit=audit,llm_model=a.llm_model,approved_vocabulary_sha256=digest(snapshot)); result['summary']['llm_calls']=len(audit); result['benchmark']=benchmark_summary(result); result['comparison']=compare(baseline,result)
    with Path(a.output).open('x') as f: json.dump(result,f,indent=2,ensure_ascii=False)
    print(json.dumps({'summary':result['summary'],'comparison':result['comparison']['counts']},indent=2))
    if result['summary']['failed_calls']: raise SystemExit(1)
if __name__=='__main__': main()
