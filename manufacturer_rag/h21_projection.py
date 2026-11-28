"""Draft projection; raw values are never silently mapped to new aliases."""
import re, unicodedata, json
from .attribute_registry import resolve
from .vocabulary_approval import digest
SIZES={'MODEL_WIDE','TWIN','TWIN_XL','FULL','QUEEN','KING','CALIFORNIA_KING'}
def norm(s): return ' '.join(unicodedata.normalize('NFKC',re.sub(r'\u00ad\s*','',s)).casefold().split())
def source_text(b):
    d=b['data']; return d.get('text','') if 'TABLE' not in b['kind'] else '\n'.join(' | '.join(str(c or '') for c in row) for row in d.get('normalized_rows',d.get('rows',[])))
def normalize(a,c,v,m):
    raw=c['raw_value'].strip(); typ=a['type']; unit=c['unit'].lower(); n=None
    if not raw or raw.upper() in {'UNKNOWN','OTHER','NOT_APPLICABLE'}: raise ValueError('Non-value or catch-all')
    if typ=='compatibility' and c['relationship'] not in {'COMPATIBLE','REQUIRED','RECOMMENDED','INCOMPATIBLE','OFFERED','UNSPECIFIED'}: raise ValueError('Invalid foundation relationship')
    if a['vocabulary']:
        entries=m['materials'] if a['vocabulary']=='materials' else v['vocabularies'][a['vocabulary']]
        r=resolve(entries,raw)
        if r['value']=='OTHER': raise ValueError('Catch-all forbidden')
        if r['status']!='RECOGNIZED': return r
        n=r['value']
    elif typ=='boolean':
        if raw.lower() not in ('true','false'): raise ValueError('Boolean required')
        n=raw.lower()=='true'
    elif typ in ('measurement','duration','integer'):
        if not re.fullmatch(r'\d+(?:\.\d+)?',raw.replace(',','')): raise ValueError('Numeric value required')
        x=float(raw.replace(',',''))
        if not 0<x<1000000: raise ValueError('Numeric range')
        if typ=='integer':
            if not x.is_integer() or unit: raise ValueError('Integer count required')
            n=int(x)
        else:
            factors={'in':25.4,'cm':10,'mm':1} if typ=='measurement' else {'year':12,'month':1}
            if unit not in factors: raise ValueError('Unsupported unit')
            n={'amount':round(x*factors[unit],6),'unit':'mm' if typ=='measurement' else 'month'}
    elif typ=='country':
        # Explicit limited mapping; unfamiliar countries remain reviewable, not guessed.
        n={'canada':'CA','united states':'US','usa':'US','united states of america':'US','china':'CN','italy':'IT','mexico':'MX','united kingdom':'GB'}.get(norm(raw))
        if n is None: raise ValueError('Country mapping requires review')
    else: raise ValueError('Unsupported type')
    if typ=='compatibility' and c['relationship'] not in {'COMPATIBLE','REQUIRED','RECOMMENDED','INCOMPATIBLE','OFFERED','UNSPECIFIED'}: raise ValueError('Invalid foundation relationship')
    if a['code']=='coil_count' and c['relationship'] not in {'TOTAL','SUPPORT_CORE','COMFORT_LAYER','PERIMETER','UNSPECIFIED'}: raise ValueError('Invalid count scope')
    if typ=='certification' and c['relationship'] not in {'PRODUCT','COMPONENT','MATERIAL','UNSPECIFIED'}: raise ValueError('Invalid certification scope')
    return {'status':'KNOWN','value':n}
def project(a,c,blocks,chunks,v,m,phase):
    if c['size'] not in SIZES or (c['size']!='MODEL_WIDE' and 'size' not in a['scopes']): raise ValueError('Invalid size')
    if c['component'] and 'component' not in a['scopes']: raise ValueError('Invalid component scope')
    refs=c['evidence']; ids=[x['id'] for x in refs]
    if not ids or len(set(ids))!=len(ids): raise ValueError('Missing or duplicate evidence')
    for x in refs:
        if x['id'] not in blocks or not norm(x['quote']) or norm(x['quote']) not in norm(source_text(blocks[x['id']])): raise ValueError('Quote not in applicable evidence')
    if phase=='PROJECTION':
        if not c['chunk_ids'] or any(i not in chunks for i in c['chunk_ids']): raise ValueError('Invalid chunk link')
        if not set(ids)<=set(e for i in c['chunk_ids'] for e in chunks[i]['unit']['evidence_ids']): raise ValueError('Evidence outside projection chunks')
    elif c['chunk_ids']: raise ValueError('Targeted extraction must cite source directly')
    if a['type'] in ('integer','measurement','duration'):
        if not re.search(r'(?<![\d.])'+re.escape(c['raw_value'].replace(',',''))+r'(?![\d.])',' '.join(x['quote'] for x in refs).replace(',','')): raise ValueError('Number absent from quote')
    if a['vocabulary'] in {'materials','firmness','construction','top_style','certification'} and norm(c['raw_value']) not in norm(' '.join(x['quote'] for x in refs)):
        raise ValueError('Raw terminology absent from quote')
    r=normalize(a,c,v,m)
    return {**c,**r,'phase':phase,'approval_status':'PENDING_REVIEW','value_id':digest([a['code'],c])}
