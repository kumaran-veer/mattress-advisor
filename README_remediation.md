# E2E-02 offline remediation
Install at project root after increment 5.2C and source approval fix. Original run must be unpublished checkpoint 3. This creates a separate run, retaining source and vocabulary approvals and rebuilding reconciliation, finalization and semantic preparation. No LLM or database calls. Do not publish without reviewing the new worksheet.

```bash
export RUN=runs/manufacturer_test_002
export FIXED=runs/manufacturer_test_002_remediated
python -m manufacturer_rag.regression_remediation --run-dir "$RUN" --output-run "$FIXED" --baseline regression_baseline/structured_attributes_approved_v1.json --historical-representation regression_baseline/document_representation_v4_integrated_b.json
REMEDIATION_SOURCE_RUN="$RUN" python -m unittest discover -s tests -p test_regression_remediation.py -v
python -m manufacturer_rag.ingestion_pipeline status --run-dir "$FIXED"
zip -r ~/Downloads/manufacturer_e2e02_remediated.zip "$FIXED"
```
Expected historical signature matches 192 -> 274 of 282; 8 unmatched remain for review. This is a checkpoint-specific offline recovery, not a general fix for new manufacturer extraction. The historical baseline and representation are pinned by canonical JSON digest. Existing validator reprocesses original candidates with current vocabulary and uniquely matching same-document/page evidence. No new vocabulary requests are introduced. All recovered values remain pending publication approval. Original run is unchanged. If execution fails, inspect the separate output directory; do not overwrite original artifacts. Controlled historical full-engine replay and general extraction completeness improvements are not included.
