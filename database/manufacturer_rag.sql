CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS manufacturer_documents (
 document_id text PRIMARY KEY, filename text NOT NULL, manufacturer text NOT NULL,
 content_sha256 text NOT NULL, imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS manufacturer_models (
 model_key text PRIMARY KEY, manufacturer text NOT NULL, collection_name text NOT NULL,
 model_name text NOT NULL
);
CREATE TABLE IF NOT EXISTS manufacturer_document_sections (
 section_id text PRIMARY KEY, document_id text NOT NULL REFERENCES manufacturer_documents(document_id) ON DELETE CASCADE,
 model_key text REFERENCES manufacturer_models(model_key), collection_key text NOT NULL,
 scope text NOT NULL CHECK (scope IN ('MODEL','COLLECTION')),
 page_number integer NOT NULL CHECK (page_number>0),
 content text NOT NULL, content_sha256 text NOT NULL,
 quality_status text NOT NULL CHECK (quality_status IN ('REVIEWED','NEEDS_REVIEW')),
 warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
 embedding vector(1536)
);
CREATE INDEX IF NOT EXISTS manufacturer_sections_model_idx ON manufacturer_document_sections(model_key);
CREATE INDEX IF NOT EXISTS manufacturer_sections_collection_idx ON manufacturer_document_sections(collection_key);
CREATE TABLE IF NOT EXISTS manufacturer_product_mappings (
 model_key text PRIMARY KEY REFERENCES manufacturer_models(model_key),
 bigcommerce_product_id bigint NOT NULL UNIQUE,
 verified_at timestamptz NOT NULL DEFAULT now(),
 verified_by text NOT NULL,
 note text
);
-- Size-dependent facts are recorded separately; never inferred from a model-wide chunk.
CREATE TABLE IF NOT EXISTS manufacturer_size_facts (
 fact_id text PRIMARY KEY, model_key text NOT NULL REFERENCES manufacturer_models(model_key),
 size text NOT NULL, attribute text NOT NULL, value_text text NOT NULL,
 source_document_id text NOT NULL REFERENCES manufacturer_documents(document_id),
 source_page integer NOT NULL, evidence_quote text NOT NULL,
 reviewed_by text NOT NULL
);
