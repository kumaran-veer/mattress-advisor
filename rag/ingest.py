"""Usage: python -m rag.ingest --root knowledge/mattress_selection"""
import argparse
import json
from pathlib import Path
import psycopg
from pgvector.psycopg import register_vector
from rag.chunker import parse_markdown
from rag.config import get_settings
from rag.embeddings import Embedder


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("knowledge/mattress_selection/knowledge_base/educational/"))
    parser.add_argument("--delete-missing", action="store_true", help="Remove documents no longer present on disk")
    args = parser.parse_args()
    root = args.root.resolve()
    settings = get_settings()
    paths = sorted(root.rglob("*.md"))
    if not paths:
        raise SystemExit(f"No Markdown files in {root}")
    docs = [parse_markdown(p, root, settings.chunk_target_tokens, settings.chunk_overlap_tokens) for p in paths]
    ids = [d.document_id for d in docs]
    if len(ids) != len(set(ids)):
        raise SystemExit("Duplicate front matter id detected. Every document needs a unique id.")
    embedder = Embedder(settings)
    with psycopg.connect(settings.database_url) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT document_id, content_sha256 FROM rag_documents")
            existing = dict(cur.fetchall())
        for doc in docs:
            if existing.get(doc.document_id) == doc.digest:
                print(f"SKIP {doc.source_path} (unchanged)")
                continue
            print(f"INDEX {doc.source_path}: {len(doc.chunks)} chunks")
            # Embed before transaction changes, so an API failure does not erase existing data.
            inputs = [f"{doc.metadata['title']} | {c['heading_path']}\n{c['content']}" for c in doc.chunks]
            vectors = []
            for i in range(0, len(inputs), 50):
                vectors.extend(embedder.embed(inputs[i:i+50]))
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("""INSERT INTO rag_documents
                        (document_id,source_path,title,category,topics,source_name,source_url,content_type,content_sha256)
                        VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s)
                        ON CONFLICT (document_id) DO UPDATE SET
                        source_path=EXCLUDED.source_path,title=EXCLUDED.title,
                        category=EXCLUDED.category,topics=EXCLUDED.topics,
                        source_name=EXCLUDED.source_name,source_url=EXCLUDED.source_url,
                        content_type=EXCLUDED.content_type,content_sha256=EXCLUDED.content_sha256,
                        updated_at=NOW()""", (
                            doc.document_id, doc.source_path, str(doc.metadata['title']),
                            doc.metadata.get('category'), json.dumps(doc.metadata.get('topics') or []),
                            doc.metadata.get('source_name'),doc.metadata.get('source_url'),
                            doc.metadata.get('content_type'),doc.digest))
                    cur.execute("DELETE FROM rag_chunks WHERE document_id=%s", (doc.document_id,))
                    for chunk, vector in zip(doc.chunks, vectors, strict=True):
                        cur.execute("""INSERT INTO rag_chunks
                            (chunk_id,document_id,chunk_index,heading_path,content,token_count,embedding)
                            VALUES (%s,%s,%s,%s,%s,%s,%s)""", (
                                chunk['chunk_id'],doc.document_id,chunk['chunk_index'],
                                chunk['heading_path'],chunk['content'],chunk['token_count'],vector))
            conn.commit()
        if args.delete_missing:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM rag_documents WHERE NOT (document_id = ANY(%s))", (ids,))
            conn.commit()
    print("Ingestion complete")

if __name__ == "__main__":
    main()
