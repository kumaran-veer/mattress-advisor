"""Usage: python -m rag.retriever 'What helps a side sleeper with shoulder pressure?'"""
import argparse
import json
import psycopg
from pgvector.psycopg import register_vector
from rag.config import get_settings
from rag.embeddings import Embedder


def search_mattress_knowledge(query: str, top_k: int = 4) -> list[dict]:
    if not query.strip():
        raise ValueError("Query cannot be empty")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20")
    settings = get_settings()
    query_vector = Embedder(settings).embed([query])[0]
    with psycopg.connect(settings.database_url) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            cur.execute("""SELECT c.chunk_id,c.document_id,c.heading_path,c.content,
                          d.title,d.category,d.source_name,d.source_url,
                          1 - (c.embedding <=> %s::vector) AS similarity
                          FROM rag_chunks c JOIN rag_documents d USING(document_id)
                          ORDER BY c.embedding <=> %s::vector LIMIT %s""",
                        (query_vector, query_vector, top_k))
            rows = cur.fetchall()
    keys = ['chunk_id','document_id','heading_path','content','title','category','source_name','source_url','similarity']
    return [dict(zip(keys, row)) for row in rows]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('query')
    parser.add_argument('--top-k',type=int,default=None)
    args = parser.parse_args()
    settings = get_settings()
    print(json.dumps(search_mattress_knowledge(args.query,args.top_k or settings.top_k),indent=2))

if __name__ == '__main__':
    main()
