# MCP + grounded LLM checkpoint extension

This extension **adds** an MCP server and LLM agent to the original RAG foundation. It does not replace your database or re-ingest your Markdown files. Copy these files into the **same project root** as your existing `rag/` directory. Do not overwrite your populated `.env` with `.env.example`.

## Prerequisites

- Python 3.12 in the activated `.venv`
- Your successful `python -m rag.retriever ...` test
- Existing `DATABASE_URL` and `OPENAI_API_KEY` in `.env`
- The code fixes the previously reported `vector <=> double precision[]` issue by explicitly casting the query vector to `::vector` in both SQL expressions.

## Install and configure

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Add this optional line to your **existing** `.env`:

```dotenv
CHAT_MODEL=gpt-4.1-mini
```

The model is configurable via `CHAT_MODEL` or `--model`. It must support Chat Completions function calling.

## Run the MCP-connected agent

Run all commands **from the project root**. The agent launches the MCP server automatically over stdio using the active Python interpreter.

```bash
python -m agent.main "I sleep on my side and wake up with shoulder pain. What mattress construction should I consider?" --trace evidence/side_sleeper.json
```

The agent chooses whether to call `search_mattress_knowledge`. To see exactly what was retrieved, open `evidence/side_sleeper.json` and inspect `tool_calls[].evidence.results[]`. A response with **zero** tool calls does not prove retrieval was used; if this happens for a technical question, adjust the routing instruction or investigate tool availability.

Test a greeting (the LLM should usually not retrieve):

```bash
python -m agent.main "Hello!" --trace evidence/greeting.json
```

## Compare grounded vs ungrounded answers

```bash
python -m agent.compare "I sleep on my side and wake up with shoulder pain. What mattress construction should I consider?" --out evidence/comparison.json
```

Inspect `baseline.answer`, `grounded.answer`, and `grounded.tool_calls[].evidence.results` in the JSON. This is your **actual** CMU evidence. Never claim an improvement without reviewing the two outputs and retrieved passages. Repeated calls incur LLM and embedding API costs.

## Inspect MCP server manually (optional)

`python -m mcp_server.server` starts an MCP stdio protocol server; it will not display an interactive CLI. Do not print to stdout in the MCP server, as that would corrupt the protocol. The agent launches it automatically.

## Failure-mode demonstration

```bash
python -m agent.main "What is the exact warranty period of Kingsdown X2?" --trace evidence/unsupported_warranty.json
```

The educational knowledge corpus is **not** an authoritative product warranty source. The agent should state it cannot verify the exact term. Inspect the result and adjust the prompt if it invents a number.

## Known limitations

- One-shot question/answer; conversation memory and next-best-question ranking are not implemented.
- Model-driven retrieval routing is nondeterministic. Verify `tool_calls` in the trace.
- Retrieved passages are not independently fact-checked. Citation numbers identify the ranked passages *in the current tool result*, not a global source catalog.
- This checkpoint does not connect to BigCommerce or inventory/ATP; do not use its responses for actual prices, stock or delivery promises.
- The project has not been end-to-end tested against your local PostgreSQL database or live LLM API. Run the supplied commands and report any traceback.
