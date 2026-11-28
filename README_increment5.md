# Increment 5 — ingestion orchestration (first operational increment)

Use `manufacturer_rag.ingestion_pipeline`, not the legacy `pipeline` module, which remains imported by other modules. Python on macOS/Linux is required (fcntl lock).

## Historical replay (no LLM, embedding, or DB calls)

```sh
python -m manufacturer_rag.ingestion_pipeline replay --run-dir runs/manufacturer_test_001 --manifest manifests/source_manifest_v4.json --pdf-dir manufacturer_pdfs --snapshot manifests/approved_vocabulary_snapshot_h36b.json
```
Requires the original approved publication worksheet `publication_review_approved.json` alongside the original pending `publication_review.json`. Replays deterministic stages and validates captured extraction lineage; does not rerun LLM stages or modify the run.

## New run

```sh
python -m manufacturer_rag.ingestion_pipeline init --run-dir runs/manufacturer_test_002 --manifest manifests/source_manifest_v4.json --pdf-dir manufacturer_pdfs --snapshot runs/manufacturer_test_001/vocabulary_snapshot_reconciled_3b1.json
python -m manufacturer_rag.ingestion_pipeline run --run-dir runs/manufacturer_test_002
```
The second command makes live LLM calls. It pauses at source_review.json, vocabulary_review.json (unless empty), and publication_review.json. Edit the named worksheet in place using the existing approval contract, then rerun the same command. Keep a separate copy of the pending worksheet for audit. No automatic database writes. `status` checks committed artifact hashes and source PDF inventory. Run directories must not be edited except for pending review worksheets. Do not manually edit pipeline_state.json.

If a stage fails, inspect `pipeline_state.json` and logs. Completed stages are skipped; partial uncommitted outputs block retry until moved aside. The structured extraction stage may reuse a complete discovery/report pair. No per-call resume guarantee. Do not delete committed artifacts. Review validators remain authoritative.

## Publication

```sh
python -m manufacturer_rag.ingestion_pipeline publish --run-dir runs/manufacturer_test_002 --dry-run
```
Actual publication requires `--release-id`, KNOWLEDGE_DATABASE_URL and OPENAI_API_KEY. Loader still supports initial publication only, or identical release replay. Use a separate empty test database; never point this at the existing manufacturer-v1 database to attempt an upgrade. Dry run prepares relational rows, not actual DB connectivity or schema verification.

## Boundaries

Snapshot reuse is explicit via init; no central registry promotion or persistent reject/defer policy. Legacy stage names and filenames remain for compatibility. New-run finalization compares against its own deterministic reconciliation outputs, not a historical experiment. Live unseen-document validation, per-call resume, database migration/merge, and repository-wide legacy cleanup remain outstanding. No files should be deleted yet.
