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

Use `--max-cost-usd` with `--approved-budget` when the remaining cumulative allowance is below the default US$5 per-run limit. The runner checks this reduced cap before each reservation alongside the existing token limits. Include any integrated prototype usage in the cumulative preflight.

## Demo rehearsal from captured evidence

Use the captured recommendation runs if network, spending, or delivery-date constraints make a live demo impractical. Show the request, evidence, product and variant identifiers, and stage outcome together. Label captured traces as a replay and label fulfillment as simulated. The recommendation CLI can be demonstrated independently of the conversational integration while the end-to-end gate is pending.

## Local chat prototype

Start captured-scenario mode from the repository root:

```bash
.venv/bin/python -m agent.prototype --port 8766
```

Open http://127.0.0.1:8766 and choose **Firmness and value**, **Adjustable base**, or **No memory foam**. Use **Why this option?** to inspect evidence and **Turn diagnostics** to inspect the Decision Agent and recommendation stages. Named manufacturer sheets appear when a model has a mapped local asset. Captured-scenario mode runs without provider calls.

To test a real guest cart in the confirmed BigCommerce test store, add `--test-cart`. The server matches the displayed SKU to its variant ID and adds one item to the session's BigCommerce cart. A cart action does not run checkout. The support link and displayed phone numbers are demo placeholders.

For a metered free-form test, add `--live-log runs/<fresh-usage-file>.json` to the launch command and type into **Message**. The browser uses the existing extractor and intent classifier, the decision graph, the recommendation agent and the composer. Template replies handle recommendation results. Educational questions retrieve source passages through the existing knowledge-base MCP tool, use metered synthesis, and show source links. The prototype uses fixed wording for size, ZIP, budget, and delivery date. For other follow-ups it can generate the wording and fall back to the selected question. The next question briefly reflects newly supplied preferences or shopping details. If the shopper asks what the previous question meant, the Advisor retrieves evidence for that question and explains it before moving on. Each process defaults to the US$5 suite guard. Use `--max-cost-usd` to set a lower cap. Include that process's usage file when checking the cumulative authorization before starting another run. Restarting creates a new session and loses in-memory conversation state.

Transcript export is off by default. Select **Include future turns in a local transcript** and then **Download transcript** to retain a JSON copy for review. The local server does not automatically write transcripts to disk. Review exports for customer information before sharing or using them as improvement examples.

| Case | What to show |
| --- | --- |
| S03 | Side-sleep and shoulder-pressure intent, variant eligibility, and the distinction between documented construction and inferred comfort. |
| S05 | Memory-foam exclusion, product-specific evidence, and withholding when composition remains unknown. Use the corrected run for the partial status if verified. |
| S06 | Adjustable-base evidence and medium-firmness preference. Show the difference between a mandatory attribute and a preference. |
| S07 and S08 | Explicit priority reversal. Explain the documented evidence tradeoff before interpreting a ranking change. |
| S10 | French compound input decomposed into two assessable needs. Verify the live result before presenting a completed bilingual recommendation. |

Rehearse the regression command above, then review the suite summaries and selected traces. Use the latest semantic findings in the development log to choose which claims to show.

For a short, reproducible recommendation demonstration, these captured cases cover three distinct decisions:

1. **S02, firm preference and value.** In `runs/ra025_live_20261128_cycle5/S02.json`, Hush Graph Iced 1 and Kingsdown Silent Partner X1 are both documented as firm. The test-store prices were US$999 and US$2,599. The ranking favors the documented fit at the lower price.
2. **S06, mandatory compatibility and optional firmness.** In `runs/ra025_live_20261128_cycle5/S06.json`, Hush Graph Iced 2 has documented adjustable-base compatibility and medium firmness. Hush Graph Iced 1 is compatible but documented as firm, so the two attributes are evaluated separately.
3. **S05, safe abstention.** In `runs/ra025_live_20261128_cycle5/S05.json`, no primary candidate could be verified to meet the memory-foam exclusion. Show the unresolved evidence and the empty recommendations. Describe the decision as withheld pending stronger evidence.

This read-only example displays the captured S06 eligibility and ranking evidence without calling providers:

```bash
.venv/bin/python - <<'PY'
import json
from pathlib import Path

trace = json.loads(Path("runs/ra025_live_20261128_cycle5/S06.json").read_text())
print("Captured replay, simulated fulfillment")
print(trace["status"], trace["stage_status"])
for match in trace["top_matches"]:
    candidate = match["candidate"]
    print(candidate["name"], candidate["sku"], candidate["price"])
    for assessment in match["preference_assessments"]:
        print(" ", assessment["preference"], assessment["alignment"], assessment["evidence_refs"])
PY
```
