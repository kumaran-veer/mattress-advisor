"""Conservative table coverage assessment; not a guarantee of visual completeness."""
import re, unicodedata

def norm(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(s or '')).casefold())

def rows(b):
    r = b['data'].get('normalized_rows') or b['data'].get('rows') or []
    return [row for row in r if any(str(c or '').strip() for c in row)]

def shape(r):
    return (len(r),len(r[0])) if r and r[0] and all(len(x)==len(r[0]) for x in r) else None

def compatible(native, visual):
    a,b=rows(native),rows(visual)
    return bool(shape(a) and shape(a)==shape(b) and all(norm(x)==norm(y) for x,y in zip(a[0],b[0])))

def assess(page):
    candidates=[b for b in page['blocks'] if b['kind']=='PDF_TABLE_CANDIDATE']
    visual=[b for b in page['blocks'] if b['kind']=='VISUAL_TABLE']
    findings=[]
    for c in candidates:
        matches=[v for v in visual if compatible(c,v)]
        # A page-level match is only unambiguous when there is one native candidate.
        if len(candidates)==1 and len(matches)==1: continue
        code='VISUAL_TABLE_MISSING' if not visual else 'TABLE_CORRESPONDENCE_REVIEW'
        findings.append(dict(issue=code,evidence_id=c['evidence_id'],bbox=c.get('bbox'),recoverable=not visual and len(candidates)==1 and bool(shape(rows(c)) and c.get('bbox'))))
    return findings
