-- Proposed schema only; do not apply until publication workflow is implemented.
CREATE TABLE manufacturer_knowledge_chunks (
 chunk_id text PRIMARY KEY, document_id text NOT NULL REFERENCES manufacturer_documents(document_id),
 page_number integer NOT NULL CHECK(page_number>0), topic text NOT NULL,
 statement text NOT NULL, evidence_quote text NOT NULL,
 claim_type text NOT NULL CHECK(claim_type IN ('TECHNICAL_SPECIFICATION','MANUFACTURER_BENEFIT_CLAIM','HEALTH_RELATED_CLAIM')),
 size_scope text NOT NULL, restricted boolean NOT NULL DEFAULT true,
 review_status text NOT NULL DEFAULT 'PENDING_REVIEW', embedding vector(1536)
);
CREATE TABLE manufacturer_knowledge_applicability (
 chunk_id text REFERENCES manufacturer_knowledge_chunks(chunk_id),
 model_key text REFERENCES manufacturer_models(model_key),
 PRIMARY KEY(chunk_id,model_key)
);
