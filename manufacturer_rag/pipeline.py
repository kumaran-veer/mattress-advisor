"""Review-first, page-scoped manufacturer PDF ingestion. No automatic catalog associations."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
from pathlib import Path


def model_key(manufacturer: str, collection: str, model: str) -> str:
    def norm(s):
        return re.sub(r'[^A-Z0-9]+', '_', s.upper()).strip('_')
    return ':'.join(map(norm, (manufacturer, collection, model)))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def prepare(manifest: dict, pdf_dir: Path) -> dict:
    import pymupdf as fitz
    documents, models, sections, warnings = [], {}, [], []
    for item in manifest['documents']:
        path = pdf_dir / item['file']
        if not path.is_file():
            raise FileNotFoundError(f"Missing PDF: {path}")
        raw = path.read_bytes()
        doc_id = 'manufacturer:' + sha(raw)[:24]
        documents.append(dict(document_id=doc_id, filename=item['file'], manufacturer=item['manufacturer'], content_sha256=sha(raw)))
        pdf = fitz.open(stream=raw, filetype='pdf')
        used = set()
        for section in item['sections']:
            page = section['page']
            if not isinstance(page, int) or page < 1 or page > len(pdf) or page in used:
                raise ValueError(f"Invalid or repeated page {page} in {path.name}")
            used.add(page)
            scope = section.get('scope', 'MODEL')
            if scope not in ('MODEL', 'COLLECTION') or (scope == 'MODEL' and not section.get('model')):
                raise ValueError(f"Invalid scope/model at {path.name} page {page}")
            collection = section.get('collection_override', item['collection'])
            collection_key = model_key(item['manufacturer'], collection, 'COLLECTION')
            key = model_key(item['manufacturer'], collection, section['model']) if scope == 'MODEL' else None
            if key:
                models[key] = dict(model_key=key, manufacturer=item['manufacturer'], collection_name=collection, model_name=section['model'])
            content = pdf[page-1].get_text(sort=True).strip()
            issues = []
            if len(content) < 450:
                issues.append('SPARSE_TEXT_REVIEW_PAGE_IMAGE')
            if not content:
                issues.append('NO_TEXT')
            if scope == 'MODEL':
                tokens = re.findall(r'[a-z0-9]+', section['model'].lower())
                if not all(t in re.findall(r'[a-z0-9]+', content.lower()) for t in tokens):
                    issues.append('MODEL_HEADING_NOT_CONFIRMED_IN_TEXT')
            if issues:
                warnings.append(dict(file=item['file'], page=page, issues=issues))
            sections.append(dict(section_id=sha(f'{doc_id}:{page}:{key or collection_key}'.encode())[:32],
                document_id=doc_id, model_key=key, collection_key=collection_key, scope=scope,
                page_number=page, content=content, content_sha256=sha(content.encode()),
                quality_status='NEEDS_REVIEW' if issues else 'REVIEWED', warnings=issues))
        pdf.close()
    return dict(documents=documents, models=list(models.values()), sections=sections, warnings=warnings)


def ingest(prepared: dict, database_url: str, *, embed: bool = False, embedding_model='text-embedding-3-small'):
    import psycopg
    from pgvector.psycopg import register_vector
    vectors = [None] * len(prepared['sections'])
    if embed:
        from openai import OpenAI
        client = OpenAI()
        for i in range(0, len(vectors), 50):
            batch = prepared['sections'][i:i+50]
            response = client.embeddings.create(model=embedding_model, dimensions=1536,
                input=[f"{s['model_key'] or s['collection_key']} | page {s['page_number']}\n{s['content']}" for s in batch])
            for item in response.data:
                vectors[i+item.index] = item.embedding
    # All changes are atomic. Existing educational rag_documents/rag_chunks are untouched.
    with psycopg.connect(database_url) as conn:
        register_vector(conn)
        with conn.transaction():
            with conn.cursor() as cur:
                for d in prepared['documents']:
                    cur.execute('''INSERT INTO manufacturer_documents(document_id,filename,manufacturer,content_sha256)
                        VALUES (%(document_id)s,%(filename)s,%(manufacturer)s,%(content_sha256)s)
                        ON CONFLICT(document_id) DO NOTHING''', d)
                for m in prepared['models']:
                    cur.execute('''INSERT INTO manufacturer_models(model_key,manufacturer,collection_name,model_name)
                        VALUES (%(model_key)s,%(manufacturer)s,%(collection_name)s,%(model_name)s)
                        ON CONFLICT(model_key) DO NOTHING''', m)
                for s,v in zip(prepared['sections'],vectors,strict=True):
                    cur.execute('''INSERT INTO manufacturer_document_sections
                        (section_id,document_id,model_key,collection_key,scope,page_number,content,content_sha256,quality_status,warnings,embedding)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)
                        ON CONFLICT(section_id) DO UPDATE SET content=EXCLUDED.content,
                        content_sha256=EXCLUDED.content_sha256,quality_status=EXCLUDED.quality_status,
                        warnings=EXCLUDED.warnings,embedding=COALESCE(EXCLUDED.embedding,manufacturer_document_sections.embedding)''',
                        (s['section_id'],s['document_id'],s['model_key'],s['collection_key'],s['scope'],s['page_number'],s['content'],s['content_sha256'],s['quality_status'],json.dumps(s['warnings']),v))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--manifest',type=Path,default=Path('manifests/initial_corpus.json'))
    p.add_argument('--source-manifest',type=Path,default=Path('manifests/source_manifest.json'))
    p.add_argument('--discover',action='store_true',help='Discover models/pages with an LLM and write DRAFT manifest')
    p.add_argument('--discovery-output',type=Path,default=Path('manifests/discovered_corpus.json'))
    p.add_argument('--llm-model',default='gpt-4o')
    p.add_argument('--correction-retries',type=int,choices=[0,1],default=1)
    p.add_argument('--visual',choices=['always','sparse','never'],default='sparse')
    p.add_argument('--approve-manifest',action='store_true',help='Explicitly approve a reviewed discovery manifest; no ingestion')
    p.add_argument('--pdf-dir',type=Path,required=True)
    p.add_argument('--report',type=Path,default=Path('manufacturer_review.json'))
    p.add_argument('--ingest',action='store_true',help='Write to PostgreSQL (requires schema applied)')
    p.add_argument('--embed',action='store_true',help='Generate OpenAI embeddings (requires --ingest)')
    a=p.parse_args()
    if a.embed and not a.ingest: p.error('--embed requires --ingest')
    from .discovery import discover, review_manifest
    if a.discover:
        if a.ingest or a.embed or a.approve_manifest:
            p.error('--discover creates a draft; run review and approval separately before ingestion')
        source=json.loads(a.source_manifest.read_text())
        draft, exceptions=discover(a.pdf_dir,source,llm_model=a.llm_model,visual=a.visual,correction_retries=a.correction_retries)
        a.discovery_output.parent.mkdir(parents=True,exist_ok=True)
        a.discovery_output.write_text(json.dumps(draft,indent=2,ensure_ascii=False))
        a.report.write_text(json.dumps({'status':'DRAFT','exceptions':exceptions,
            'documents':len(draft['documents']),
            'models':sum(sum(s['scope']=='MODEL' for s in d['sections']) for d in draft['documents']),
            'review_required':sum(sum(bool(r.get('issues')) or r['scope']=='UNCERTAIN' for r in d['discovered_pages']) for d in draft['documents']),
            'pages':sum(len(d['discovered_pages']) for d in draft['documents']),
            'candidate_inventory':[{'file':d['file'],'models':d['document_context'].get('models',[]),'pages':d['discovered_pages']} for d in draft['documents']],
            'model_inventory':[{'file':d['file'],'vendor_id':d['vendor_id'],
                'models':[{'page':s['page'],'collection':s['collection_override'],
                           'model':s['model'],'status':s['validation_status']}
                          for s in d['sections'] if s['scope']=='MODEL']} for d in draft['documents']]},indent=2))
        print(f'DRAFT manifest: {a.discovery_output}; review exceptions: {len(exceptions)}; report: {a.report}')
        return
    manifest=json.loads(a.manifest.read_text())
    if a.approve_manifest:
        if a.ingest or a.embed: p.error('approval and ingestion must be separate steps')
        if manifest.get('manifest_version')!=3: p.error('Only generated v3 manifests can be approved')
        review_manifest(manifest,a.pdf_dir,require_approval=False)
        unresolved=[(d['file'],r['page'],r['issues']) for d in manifest['documents'] for r in d.get('discovered_pages',[]) if r.get('issues') or r.get('scope')=='UNCERTAIN']
        unresolved += [(d['file'],s['page'],s['issues']) for d in manifest['documents'] for s in d['sections'] if s.get('validation_status')!='VALIDATED' or s.get('issues')]
        if unresolved:
            p.error(f'{len(unresolved)} discovery exceptions remain; inspect/correct discovered_pages issues before approval')
        manifest['review_status']='APPROVED'
        a.manifest.write_text(json.dumps(manifest,indent=2,ensure_ascii=False))
        print(f'APPROVED: {a.manifest}. Confirm all page/model mappings were manually reviewed.')
        return
    if a.ingest and manifest.get('manifest_version')!=3: p.error('Ingestion requires approved discovery manifest')
    if manifest.get('manifest_version')==3:
        review_manifest(manifest,a.pdf_dir,require_approval=a.ingest)
    if a.ingest and any(s.get("content_type")=="SHARED_TECHNOLOGY" for d in manifest["documents"] for s in d["sections"]): p.error("Shared evidence ingestion requires the next explicit model-association patch")
    prepared=prepare(manifest,a.pdf_dir)
    a.report.write_text(json.dumps(prepared,indent=2,ensure_ascii=False))
    print(f"Prepared {len(prepared['documents'])} documents, {len(prepared['models'])} models, {len(prepared['sections'])} sections; {len(prepared['warnings'])} warnings")
    print(f'Review report: {a.report}')
    if a.ingest:
        import os
        url=os.getenv('DATABASE_URL')
        if not url: raise SystemExit('DATABASE_URL required')
        ingest(prepared,url,embed=a.embed)
        print('PostgreSQL ingestion complete')

if __name__=='__main__': main()
