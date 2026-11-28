"""Static manufacturer dependency inventory; no files are removed."""
import ast, csv, json, argparse
from pathlib import Path
ROOTS={'ingestion_pipeline','source_ingestion','structured_ingestion'}
def audit(root):
    files={p.stem:p for p in (root/'manufacturer_rag').glob('*.py')}; edges={}
    for name,p in files.items():
        deps=set()
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n,ast.ImportFrom):
                if n.level==1: deps.update([n.module] if n.module else [a.name for a in n.names])
                elif n.module=='manufacturer_rag': deps.update(a.name for a in n.names)
                elif n.module and n.module.startswith('manufacturer_rag.'): deps.add(n.module.split('.')[1])
            elif isinstance(n,ast.Import): deps.update(a.name.split('.')[1] for a in n.names if a.name.startswith('manufacturer_rag.'))
        edges[name]=deps&files.keys()
    closure=set(ROOTS); todo=list(closure)
    while todo:
        for d in edges[todo.pop()]-closure: closure.add(d); todo.append(d)
    rows=[]
    for name,p in sorted(files.items()):
        status='RETAIN' if name in closure or name=='__init__' else 'REGRESSION' if name=='release_replay' else 'REFACTOR' if name in {'retrieval','pipeline','reviewed_knowledge','verify_mapping'} else 'ARCHIVE_CANDIDATE'
        rows.append((str(p.relative_to(root)),status,';'.join(sorted(edges[name]))))
    for p in sorted((root/'manifests').glob('*.json')):
        status='RETAIN' if p.name in {'source_manifest_v4.json','approved_vocabulary_snapshot_v4.json'} else 'REGRESSION_OR_LEGACY_REVIEW'
        rows.append((str(p.relative_to(root)),status,''))
    for p in sorted((root/'tests').glob('*.py')): rows.append((str(p.relative_to(root)),'REGRESSION',''))
    for p in sorted((root/'config'/'manufacturer').glob('*.json')): rows.append((str(p.relative_to(root)),'RETAIN',''))
    rows.append(('manufacturer_rag/knowledge_schema.sql','RETAIN',''))
    return closure,rows
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--root',type=Path,default=Path('.')); p.add_argument('--output',type=Path,required=True); a=p.parse_args(); c,r=audit(a.root)
    forbidden={'pipeline','extraction','representation','legacy_representation','retrieval'}|{x for x in c if x.startswith('h') and x[1:2].isdigit()}
    if c&forbidden: raise SystemExit('Legacy dependency: '+str(sorted(c&forbidden)))
    with a.output.open('w',newline='') as f: w=csv.writer(f); w.writerow(['path','disposition','direct_manufacturer_imports']); w.writerows(r)
    print(json.dumps({'status':'PASSED','operational_modules':len(c),'inventory_rows':len(r),'legacy_dependencies':sorted(c&forbidden)},indent=2))
