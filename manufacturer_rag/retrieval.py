"""Fail-closed, parent-product-scoped evidence lookup."""
import os


def search_product_evidence(bigcommerce_product_id: int, query: str, top_k: int = 4, *, include_unreviewed: bool = False) -> list[dict]:
    if not isinstance(bigcommerce_product_id, int) or bigcommerce_product_id <= 0:
        raise ValueError('A verified positive BigCommerce parent product ID is required')
    if not query.strip() or not 1 <= top_k <= 10:
        raise ValueError('Query must be nonempty and top_k between 1 and 10')
    import psycopg
    from pgvector.psycopg import register_vector
    from openai import OpenAI
    url=os.environ['DATABASE_URL']
    with psycopg.connect(url) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            cur.execute('SELECT model_key FROM manufacturer_product_mappings WHERE bigcommerce_product_id=%s',(bigcommerce_product_id,))
            found=cur.fetchone()
            if not found:
                return []  # no speculative fuzzy model matching
            key=found[0]
            cur.execute('SELECT manufacturer,collection_name FROM manufacturer_models WHERE model_key=%s',(key,))
            manufacturer,collection=cur.fetchone()
            from manufacturer_rag.pipeline import model_key
            collection_key=model_key(manufacturer,collection,'COLLECTION')
            # Filter identity and review status before semantic ranking.
            cur.execute('''SELECT COUNT(*) FROM manufacturer_document_sections
                WHERE (model_key=%s OR (scope='COLLECTION' AND collection_key=%s AND %s))
                AND (%s OR quality_status='REVIEWED') AND embedding IS NOT NULL''',
                (key,collection_key,collection not in (None, "", "UNSPECIFIED"),include_unreviewed))
            if cur.fetchone()[0]==0:
                return []
            vector=OpenAI().embeddings.create(model=os.getenv('EMBEDDING_MODEL','text-embedding-3-small'),dimensions=1536,input=[query]).data[0].embedding
            cur.execute('''SELECT s.section_id,s.model_key,s.scope,s.page_number,s.content,s.quality_status,
                d.filename,d.manufacturer,1-(s.embedding <=> %s::vector) AS similarity
                FROM manufacturer_document_sections s JOIN manufacturer_documents d USING(document_id)
                WHERE (s.model_key=%s OR (s.scope='COLLECTION' AND s.collection_key=%s AND %s))
                AND (%s OR s.quality_status='REVIEWED') AND s.embedding IS NOT NULL
                ORDER BY s.embedding <=> %s::vector LIMIT %s''',
                (vector,key,collection_key,collection not in (None, "", "UNSPECIFIED"),include_unreviewed,vector,top_k))
            columns=['section_id','model_key','scope','page_number','content','quality_status','source_document','manufacturer','similarity']
            return [dict(zip(columns,row)) for row in cur.fetchall()]


def search_reviewed_product_evidence(bigcommerce_product_id: int, query: str,
                                     top_k: int = 4, *, size: str | None = None) -> list[dict]:
    """Rank published evidence for a verified product and optional explicit size."""
    import json
    from .reviewed_knowledge import SIZES

    if type(bigcommerce_product_id) is not int or bigcommerce_product_id <= 0:
        raise ValueError('A verified positive BigCommerce parent product ID is required')
    if not query.strip() or not 1 <= top_k <= 10:
        raise ValueError('Query must be nonempty and top_k between 1 and 10')
    if size is not None and size not in SIZES:
        raise ValueError('Use an explicit canonical mattress size')

    import psycopg
    from openai import OpenAI

    eligible = """
        FROM manufacturer_product_mappings m
        JOIN manufacturer_reviewed_applicability a USING (model_key)
        JOIN manufacturer_reviewed_knowledge k USING (chunk_id)
        JOIN manufacturer_documents d USING (document_id)
        WHERE m.bigcommerce_product_id = %s
          AND (k.size_scope = 'MODEL_WIDE' OR k.size_scope = %s)
    """
    with psycopg.connect(os.environ['DATABASE_URL']) as conn, conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        cur.execute('SELECT embedding_model FROM manufacturer_reviewed_snapshot')
        snapshot = cur.fetchone()
        if snapshot is None:
            return []
        cur.execute('SELECT 1 ' + eligible + ' LIMIT 1', (bigcommerce_product_id, size))
        if cur.fetchone() is None:
            return []
        vector = OpenAI().embeddings.create(
            model=snapshot[0], dimensions=1536, input=[query],
        ).data[0].embedding
        encoded_vector = json.dumps(vector)
        cur.execute('''SELECT k.chunk_id, a.model_key, k.size_scope, k.attribute,
            k.page_number, k.statement, k.source_locator, d.filename,
            d.manufacturer, 1 - (k.embedding <=> %s::vector) AS similarity
            ''' + eligible + ' ORDER BY k.embedding <=> %s::vector, k.chunk_id LIMIT %s',
            (encoded_vector, bigcommerce_product_id, size, encoded_vector, top_k))
        columns = ['chunk_id', 'model_key', 'size_scope', 'attribute', 'page_number',
                   'content', 'source_locator', 'source_document', 'manufacturer', 'similarity']
        return [dict(zip(columns, row)) for row in cur.fetchall()]
