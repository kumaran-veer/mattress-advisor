# Local execution guide
From existing mattress_advisor root, inspect git status, Python version, .venv, dependency manifests, local PostgreSQL/pgvector, MCP launch configuration and BigCommerce test endpoint. Never print credentials. Confirm read-only tools and API budget. Do not blindly install dependencies or overwrite files. Actual local paths/configuration must be discovered.

```bash
source .venv/bin/activate
python -m unittest discover -s tests -p 'test_ra02*.py' -v
```
RA-02.5 expected 47 tests if installed; 43 confirmed for RA-02.4.10. Delivered patch RA02_5_patch.zip is separate from this documentation package; inspect diff before applying. Preserve prior outputs. After owner approves paid run:
```bash
export RA02_TPM_BUDGET=180000
python -m evaluation.run_recommendation_suite \
  --base-request runs/ra02/scenario_01.json \
  --suite runs/ra02410/requests.json \
  --output runs/ra025 \
  --concurrency 1 \
  --approved-budget
```
Use fresh output directory if runs/ra025 already exists. If exact requests missing, use docs/baseline_requests.json after verifying no sensitive fields and compatibility. Base request required by CLI even with suite. Check dates/availability before interpreting results. API pacing default 180k TPM is not a monetary cap; confirm spending limit separately. Historical reported GPT-4o quota 450k TPM, may change. Record actual model and configuration. Inspect summary.json and each S01–S10.json; api_metrics includes chat attempts/tokens, not MCP embeddings. No need to rerun old baselines unless owner approves a controlled comparison. Use Git checkpoints and report diffs; do not push without approval.

The approved-budget mode requires the generalized path, concurrency of at most two, the approved default models and a fresh output directory. Run the historical comparison serially. It reserves estimated chat input and the output cap before every attempt, then records provider-reported chat usage when available. Each MCP embedding call reserves a byte-based upper bound for the query and up to two SDK retries. `usage.json` records conservative reservations and their estimated cost. Provider billing is the source for actual dollar charges. Track the aggregate limit across suites separately.
