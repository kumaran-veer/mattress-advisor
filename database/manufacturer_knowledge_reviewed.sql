-- Apply after manufacturer_rag.sql. This table set holds the active reviewed snapshot.
CREATE TABLE IF NOT EXISTS manufacturer_reviewed_knowledge (
    chunk_id text PRIMARY KEY,
    document_id text NOT NULL REFERENCES manufacturer_documents(document_id),
    page_number integer NOT NULL CHECK (page_number > 0),
    source_locator text NOT NULL CHECK (length(source_locator) > 0),
    attribute text NOT NULL,
    statement text NOT NULL,
    size_scope text NOT NULL CHECK (size_scope IN
        ('MODEL_WIDE','TWIN','TWIN_XL','FULL','QUEEN','KING','CALIFORNIA_KING')),
    embedding vector(1536) NOT NULL
);
CREATE TABLE IF NOT EXISTS manufacturer_reviewed_applicability (
    chunk_id text NOT NULL REFERENCES manufacturer_reviewed_knowledge(chunk_id) ON DELETE CASCADE,
    model_key text NOT NULL REFERENCES manufacturer_models(model_key),
    PRIMARY KEY (chunk_id, model_key)
);
CREATE INDEX IF NOT EXISTS manufacturer_reviewed_applicability_model_idx
    ON manufacturer_reviewed_applicability(model_key);
CREATE TABLE IF NOT EXISTS manufacturer_reviewed_snapshot (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    knowledge_version integer NOT NULL CHECK (knowledge_version > 0),
    corpus_sha256 text NOT NULL,
    embedding_model text NOT NULL
);
