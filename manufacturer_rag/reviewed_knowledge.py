"""Publish explicitly reviewed Stage 2B specifications as one pgvector snapshot."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path

SIZES = frozenset({'TWIN', 'TWIN_XL', 'FULL', 'QUEEN', 'KING', 'CALIFORNIA_KING'})
DEFAULT_EMBEDDING_MODEL = 'text-embedding-3-small'


def publication_rows(corpus):
    review = corpus['stage_2b_review']
    provenance = review['approved_chunk_provenance']
    documents = {row['document_id']: row for row in corpus['documents']}
    models = {row['model_key']: row for row in corpus['models']}
    chunks = {row['chunk_id']: row for row in corpus['chunks']}
    approved = {key for key, row in chunks.items()
                if row['review_status'] == 'APPROVED' and row['restricted'] is False}
    if not approved or approved != provenance.keys():
        raise ValueError('Approval and source-review provenance must agree')
    if len(chunks) != len(corpus['chunks']):
        raise ValueError('Duplicate chunk identity')
    links = defaultdict(set)
    for link in corpus['applicability']:
        key, model = link['chunk_id'], link['model_key']
        if key not in chunks or model not in models or model in links[key]:
            raise ValueError('Invalid or duplicate model applicability')
        links[key].add(model)

    rows = []
    for key in sorted(approved):
        chunk = chunks[key]
        unit = chunk['unit']
        document = documents[chunk['document_id']]
        locator = provenance[key]['source_locator']
        if (chunk['issues'] or chunk['page'] < 1 or not locator.strip()
                or document['sha256'] != review['source_sha256']
                or unit['claim_type'] != 'TECHNICAL_SPECIFICATION'
                or unit['size'] not in SIZES | {'MODEL_WIDE'}
                or not unit['statement'].strip() or not links[key]
                or any(models[model]['vendor_id'] != document['vendor_id'] for model in links[key])):
            raise ValueError(f'Invalid reviewed specification {key}')
        rows.append((chunk, document, locator, [models[model] for model in sorted(links[key])]))
    return rows


def publish(path, database_url, client, embedding_model=DEFAULT_EMBEDDING_MODEL):
    import psycopg

    raw = path.read_bytes()
    corpus = json.loads(raw)
    rows = publication_rows(corpus)
    version = corpus['knowledge_version']
    fingerprint = hashlib.sha256(raw).hexdigest()

    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute('LOCK TABLE manufacturer_reviewed_snapshot IN EXCLUSIVE MODE')
        cur.execute('SELECT knowledge_version, corpus_sha256, embedding_model FROM manufacturer_reviewed_snapshot')
        current = cur.fetchone()
        if current == (version, fingerprint, embedding_model):
            return len(rows)
        if current and current[0] >= version:
            raise ValueError('Use a newer knowledge version to replace the active snapshot')

        response = client.embeddings.create(
            model=embedding_model, dimensions=1536,
            input=[chunk['unit']['statement'] for chunk, _, _, _ in rows],
        )
        vectors = {item.index: item.embedding for item in response.data}
        if set(vectors) != set(range(len(rows))) or any(len(v) != 1536 for v in vectors.values()):
            raise ValueError('Incomplete or invalid embedding response')

        cur.execute('DELETE FROM manufacturer_reviewed_knowledge')
        for index, (chunk, document, locator, models) in enumerate(rows):
            document_id = document['document_id']
            cur.execute('''INSERT INTO manufacturer_documents
                (document_id, filename, manufacturer, content_sha256) VALUES (%s,%s,%s,%s)
                ON CONFLICT (document_id) DO NOTHING''',
                (document_id, document['filename'], document['vendor_id'], document['sha256']))
            cur.execute('SELECT manufacturer, content_sha256 FROM manufacturer_documents WHERE document_id=%s',
                        (document_id,))
            if cur.fetchone() != (document['vendor_id'], document['sha256']):
                raise ValueError(f'Document identity conflict: {document_id}')
            unit = chunk['unit']
            cur.execute('''INSERT INTO manufacturer_reviewed_knowledge
                (chunk_id, document_id, page_number, source_locator, attribute, statement, size_scope, embedding)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector)''',
                (chunk['chunk_id'], document_id, chunk['page'], locator, unit['attribute'],
                 unit['statement'], unit['size'], json.dumps(vectors[index])))
            for model in models:
                key = model['model_key']
                identity = (model['vendor_id'], model['collection'], model['model'])
                cur.execute('''INSERT INTO manufacturer_models
                    (model_key, manufacturer, collection_name, model_name) VALUES (%s,%s,%s,%s)
                    ON CONFLICT (model_key) DO NOTHING''', (key, *identity))
                cur.execute('SELECT manufacturer, collection_name, model_name FROM manufacturer_models WHERE model_key=%s',
                            (key,))
                if cur.fetchone() != identity:
                    raise ValueError(f'Model identity conflict: {key}')
                cur.execute('INSERT INTO manufacturer_reviewed_applicability VALUES (%s,%s)',
                            (chunk['chunk_id'], key))
        cur.execute('''INSERT INTO manufacturer_reviewed_snapshot VALUES (true,%s,%s,%s)
            ON CONFLICT (singleton) DO UPDATE SET knowledge_version=EXCLUDED.knowledge_version,
            corpus_sha256=EXCLUDED.corpus_sha256, embedding_model=EXCLUDED.embedding_model''',
            (version, fingerprint, embedding_model))
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--validate-only', action='store_true')
    args = parser.parse_args()
    if args.validate_only:
        print(f'Validated {len(publication_rows(json.loads(args.corpus.read_bytes())))} reviewed chunks')
        return
    from openai import OpenAI
    count = publish(args.corpus, os.environ['DATABASE_URL'], OpenAI(),
                    os.getenv('EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL))
    print(f'Active reviewed snapshot contains {count} chunks')


if __name__ == '__main__':
    main()
