"""Stage 1A.1: offline V4 registration validation; no LLM or DB calls."""
import argparse, json, re, hashlib
from pathlib import Path
from collections import Counter

def validate(source, pdf_dir):
    errors=[]; warnings=[]; rows=[]; documents=[]; vendors=set(); files=set(); by_sku={}; by_model={}; names={}
    def fail(msg): errors.append(msg)
    def string(x): return isinstance(x,str) and bool(x.strip()) and x==x.strip()
    def norm(x): return x.casefold() if isinstance(x,str) else None
    def items(x,k,where):
        a=x.get(k) if isinstance(x,dict) else None
        if not isinstance(a,list) or not a: fail(f'{where}: {k} must be a nonempty array'); return []
        return a
    if not isinstance(source,dict) or type(source.get('manifest_version')) is not int or source['manifest_version']!=4:
        fail('Expected manifest_version 4'); return dict(status='FAILED',errors=errors,warnings=warnings)
    for v in items(source,'vendors','manifest'):
        if not isinstance(v,dict): fail('Invalid vendor object'); continue
        vid=v.get('vendor_id')
        if not isinstance(vid,str) or not re.fullmatch(r'[A-Z][A-Z0-9_]*',vid): fail(f'Invalid vendor_id: {vid!r}'); continue
        if vid in vendors: fail(f'Duplicate vendor: {vid}')
        vendors.add(vid)
        for d in items(v,'documents',vid):
            if not isinstance(d,dict): fail(f'{vid}: invalid document'); continue
            f=d.get('file')
            if not string(f) or Path(f).name!=f or '/' in f or '\\' in f or not f.lower().endswith('.pdf'): fail(f'{vid}: invalid filename {f!r}'); continue
            if f.casefold() in files: fail(f'Duplicate document: {f}')
            files.add(f.casefold()); path=pdf_dir/f
            record=dict(vendor_id=vid,file=f)
            try:
                if not path.is_file() or not path.resolve().is_relative_to(pdf_dir.resolve()): raise ValueError('Missing or unsafe PDF path')
                import pymupdf
                with pymupdf.open(path) as pdf:
                    if not pdf.is_pdf or pdf.needs_pass or len(pdf)==0: raise ValueError('Unreadable, encrypted or empty PDF')
                    record['pages']=len(pdf)
                record['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
            except Exception as e: fail(f'{f}: {e}')
            documents.append(record); collections=set(); local=set()
            for c in items(d,'collections',f):
                if not isinstance(c,dict): fail(f'{f}: invalid collection'); continue
                cn=c.get('collection_name')
                if cn is not None and not string(cn): fail(f'{f}: invalid collection name'); continue
                if 'collection_name' not in c: fail(f'{f}: collection_name required (null allowed)')
                if norm(cn) in collections: fail(f'{f}: duplicate collection {cn!r}')
                collections.add(norm(cn))
                for m in items(c,'models',f'{f}/{cn}'):
                    if not isinstance(m,dict): fail(f'{f}: invalid model'); continue
                    model,sku,name=(m.get(k) for k in ('model','product_sku','product_name'))
                    if not all(map(string,(model,sku,name))): fail(f'{f}/{cn}: model, product_sku and product_name must be nonempty strings: {m!r}'); continue
                    ident=(vid,norm(cn),norm(model)); sk=sku.casefold()
                    if ident in local: fail(f'{f}: duplicate model {ident}')
                    local.add(ident)
                    if sk in by_sku and by_sku[sk]!=(ident,sku,name): fail(f'Conflicting SKU registration: {sku}')
                    if ident in by_model and by_model[ident]!=sku: fail(f'Model assigned multiple SKUs: {ident}')
                    by_sku[sk]=(ident,sku,name); by_model[ident]=sku
                    if norm(name) in names and names[norm(name)]!=sku: warnings.append(f'Duplicate product name across SKUs: {name}')
                    names[norm(name)]=sku
                    rows.append(dict(vendor_id=vid,file=f,collection_name=cn,model=model,product_sku=sku,product_name=name))
    return dict(status='FAILED' if errors else 'PASSED',vendors=len(vendors),documents=len(documents),collections=len({(r['vendor_id'],norm(r['collection_name'])) for r in rows}),products=len(by_sku),registrations=len(rows),pages=sum(d.get('pages',0) for d in documents),errors=errors,warnings=warnings,document_inventory=documents,product_inventory=rows)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--manifest',type=Path,required=True); p.add_argument('--pdf-dir',type=Path,required=True); p.add_argument('--report',type=Path,required=True); a=p.parse_args()
    if a.report.exists() or a.report.resolve()==a.manifest.resolve(): p.error('Use a new report path')
    try: source=json.loads(a.manifest.read_text()); report=validate(source,a.pdf_dir)
    except (ValueError,OSError) as e: report=dict(status='FAILED',errors=[str(e)],warnings=[])
    a.report.parent.mkdir(parents=True,exist_ok=True)
    with a.report.open('x') as f: json.dump(report,f,indent=2,ensure_ascii=False)
    print({k:v for k,v in report.items() if k not in ('document_inventory','product_inventory')}); raise SystemExit(0 if report['status']=='PASSED' else 1)
if __name__=='__main__': main()
