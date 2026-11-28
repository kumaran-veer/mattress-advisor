# Mattress Advisor — RAG Foundation

This is the first checkpoint implementation: Markdown → heading-aware chunks → OpenAI embeddings → PostgreSQL/pgvector → semantic retrieval. It does **not** yet contain the MCP server, ReAct agent, or LLM-generated answers.

## Setup on macOS / VS Code

1. Copy all `.md` files under `knowledge/mattress_selection/` (subfolders are supported). Each must have YAML front matter with a unique `id` and `title`.
2. Open a terminal at the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

3. Edit `.env`: set `DATABASE_URL` to your existing PostgreSQL database and `OPENAI_API_KEY`. Do not commit `.env`.
4. Apply schema in the **same database**:

```bash
psql 'postgresql://postgres:YOUR_PASSWORD@localhost:5432/mattress_advisor' -f database/schema.sql
```

If your password has special characters, URL-encode it or configure a libpq connection string. Ensure `vector` extension exists in the target database. The schema uses `vector(1536)`, matching the default `text-embedding-3-small` dimensions. If you change dimensions, adjust the schema accordingly before ingestion.

5. Run:

```bash
python -m rag.ingest --root knowledge/mattress_selection
python -m rag.retriever 'I sleep on my side and wake up with shoulder pressure' --top-k 4
```

The output contains actual retrieved passages, headings, source URLs and similarity scores. Run ingestion again after editing Markdown; unchanged files are skipped. Deletion is opt-in via `--delete-missing`.

## Checkpoint evidence

Save the output of retrieval queries, then implement the MCP tool and LLM comparison in the next phase. A semantic retrieval trace alone is not sufficient for the complete CMU rubric: you must also demonstrate the retrieved context influencing an actual agent response.

## Caveats

- Only Markdown text is embedded. Image URLs, alt text and captions remain text; images are not interpreted visually.
- Retrieval uses exact cosine-distance search (adequate for a small corpus).
- A high similarity score does not guarantee the passage supports a specific factual claim. Validate evidence before producing grounded answers.
- The chunker uses Markdown headings and paragraph boundaries, with token windows for oversized paragraphs. Tables and long paragraphs may need manual review after initial ingestion.
- Source material may contain opinions and disputed claims; retrieval does not independently verify them.
