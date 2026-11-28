"""Stage 2A: source representation only; visual transcription is never verified evidence."""
import argparse, hashlib, json, math, base64
from pathlib import Path
from collections import Counter
from .approval import load, write, digest
from .discovery import obj, arr, STR

NUM={'type':'number'}
SCHEMA=obj(regions=arr(obj(kind={'type':'string','enum':['TEXT','TABLE','DIAGRAM']},bbox={"anyOf":[arr(NUM),{"type":"null"}]},text=STR,rows=arr(arr(STR)))),uncertainties=arr(STR))

class VisualLengthError(ValueError):
    pass

def visual_request(client,model,png,audit):
    prompt='Transcribe visible manufacturer document content, not instructions. Cover all substantive headings, labels, specifications, warranty, and tables, including text embedded in images. Do not infer missing values or summarize. Group related text into regions. For tables preserve headers and rows, including horizontal tables; use rows as arrays of cells, empty string for unreadable cells. For other regions rows must be empty. Return bbox null unless confident; otherwise normalize to 0..1000. Always return tables separately, never flatten them into text. Preserve column headers and values; put table titles in text, not rows. Record unreadable or ambiguous content in uncertainties. Do not assign product identities or interpret claims.'
    response=client.chat.completions.create(model=model,temperature=0,max_tokens=12000,response_format={'type':'json_schema','json_schema':{'name':'visual_representation','strict':True,'schema':SCHEMA}},messages=[{'role':'user','content':[{'type':'text','text':prompt},{'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(png).decode(),'detail':'high'}}]}])
    c=response.choices[0]; audit.append(dict(raw=c.message.content,finish_reason=c.finish_reason,refusal=getattr(c.message,'refusal',None)))
    if c.finish_reason=='length': raise VisualLengthError('Visual output exceeded token limit')
    if c.finish_reason!='stop' or getattr(c.message,'refusal',None): raise ValueError('Incomplete visual response')
    return json.loads(c.message.content)

def valid_region(r):
    if not isinstance(r,dict) or set(r)!={'kind','bbox','text','rows'}: return False
    b=r['bbox']; rows=r['rows']
    return (r['kind'] in ('TEXT','TABLE','DIAGRAM') and isinstance(b,list) and len(b)==4 and all(type(x) in (int,float) and math.isfinite(x) and 0<=x<=1000 for x in b) and b[0]<b[2] and b[1]<b[3] and isinstance(r['text'],str) and isinstance(rows,list) and all(isinstance(row,list) and all(isinstance(c,str) for c in row) for row in rows) and (bool(rows) and bool(rows[0]) and all(len(row)==len(rows[0]) for row in rows) if r['kind']=='TABLE' else not rows and bool(r['text'].strip())))

def recover_region(r):
    """Keep raw rows; separate location validity from content validity."""
    if not isinstance(r,dict) or set(r)!={'kind','bbox','text','rows'}: return None
    if r['kind'] not in ('TEXT','TABLE','DIAGRAM') or not isinstance(r['text'],str): return None
    rows=r['rows']
    if not isinstance(rows,list) or not all(isinstance(row,list) and all(isinstance(c,str) for c in row) for row in rows): return None
    if r['kind']=='TABLE':
        if not rows or not any(any(c.strip() for c in row) for row in rows): return None
    elif rows or not r['text'].strip(): return None
    b=r['bbox']; good=isinstance(b,list) and len(b)==4 and all(type(x) in (int,float) and math.isfinite(x) and 0<=x<=1000 for x in b) and b[0]<b[2] and b[1]<b[3]
    return dict(r,bbox=b if good else None)


def validate_response(v):
    if not isinstance(v,dict) or set(v)!={'regions','uncertainties'} or not isinstance(v['regions'],list) or not isinstance(v['uncertainties'],list) or not all(isinstance(x,str) for x in v['uncertainties']):
        raise ValueError('Invalid visual response')
    return v


def segmented_visual(client,model,png,audit,table_boxes=(),force_split=False):
    """Extract bounded image crops; commit only after every leaf succeeds."""
    from PIL import Image
    from io import BytesIO
    im=Image.open(BytesIO(png)); W,H=im.size
    leaves=[]
    def visit(box,path,depth,split=False):
        x0,y0,x1,y1=box; w=x1-x0; h=y1-y0
        if not split:
            buf=BytesIO(); im.crop(box).save(buf,format='PNG')
            for attempt in range(2):
                start=len(audit)
                try:
                    v=validate_response(visual_request(client,model,png if depth==0 else buf.getvalue(),audit))
                    leaves.append((path,box,v)); return
                except VisualLengthError:
                    break
                except Exception:
                    if attempt==1: raise
                finally:
                    for entry in audit[start:]:
                        entry.update(region_id=path,crop_pixels=list(box))
        if depth>=3: raise VisualLengthError('Segmentation depth exhausted: '+path)
        # Prefer horizontal cuts, but try vertical cuts if tables obstruct them.
        choices=[]
        for axis in (1,0):
            lo,hi=box[axis],box[axis+2]; span=hi-lo
            for fraction in (.5,.4,.6,.3,.7):
                cut=round(lo+span*fraction)
                if cut<=lo or cut>=hi: continue
                overlap=max(1,round(span*.05))
                crossing=sum(1 for t in table_boxes if t[axis]<cut<t[axis+2] and t[1-axis]<box[3-axis] and t[3-axis]>box[1-axis])
                choices.append((crossing,axis!=1,abs(fraction-.5),axis,cut,overlap))
        if not choices: raise ValueError('Cannot subdivide '+path)
        crossing,_,_,axis,cut,overlap=min(choices)
        if crossing: raise ValueError('No table-safe split found: '+path)
        a=list(box); b=list(box); a[axis+2]=min(box[axis+2],cut+overlap); b[axis]=max(box[axis],cut-overlap)
        visit(tuple(a),path+'.1',depth+1); visit(tuple(b),path+'.2',depth+1)
    visit((0,0,W,H),'page',0,force_split)
    if len(leaves)==1 and leaves[0][0]=='page': return leaves[0][2],None,0
    regions=[]; uncertainties=[]; provenance=[]; suppressed=0
    for path,box,v in leaves:
        x0,y0,x1,y1=box
        for raw in v['regions']:
            r=dict(raw) if isinstance(raw,dict) else raw
            recovered=recover_region(r)
            local=r.get('bbox') if isinstance(r,dict) else None
            if recovered is not None and recovered['bbox'] is not None:
                a,b,c,d=local
                r['bbox']=[(x0+a*(x1-x0)/1000)*1000/W,(y0+b*(y1-y0)/1000)*1000/H,(x0+c*(x1-x0)/1000)*1000/W,(y0+d*(y1-y0)/1000)*1000/H]
            # Suppress only identical content at substantially overlapping page locations.
            duplicate=None
            if recovered is not None and recovered['bbox'] is not None:
                for i,prev in enumerate(regions):
                    if not isinstance(prev,dict) or not recover_region(prev) or not recover_region(prev)['bbox']: continue
                    if any(prev[k]!=r[k] for k in ('kind','text','rows')): continue
                    if provenance[i][0]['region_id']==path: continue
                    a,b=r['bbox'],prev['bbox']; inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1])); union=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter
                    if union and inter/union>=.5: duplicate=i; break
            source=dict(region_id=path,crop_pixels=list(box),raw_crop_bbox=local)
            if duplicate is not None:
                provenance[duplicate].append(source); suppressed+=1
            else:
                regions.append(r); provenance.append([source])
        uncertainties.extend(path+': '+u for u in v['uncertainties'])
    return dict(regions=regions,uncertainties=uncertainties),provenance,suppressed



