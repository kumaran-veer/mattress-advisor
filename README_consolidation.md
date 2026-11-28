# Manufacturer consolidation increment 1
Apply to a backed-up project copy from its root. The patch replaces three modules and adds an offline regression command and test. No database changes are required.

Run `python -m manufacturer_rag.release_replay` and `python -m unittest discover -s tests -p test_release_replay.py -v`.

The file disposition CSV covers the uploaded inventory. ARCHIVE_CANDIDATE is conditional, not permission to delete. No files are safe to permanently delete solely on this review. Keep historical artifacts until upstream replay is migrated. Existing tests that invoke knowledge_approval with an unapproved worksheet must be updated to supply explicit reviewed decisions; this is intentional fail-closed behavior.

The publication loader still supports initial publication and same-release replay only. A different release in an occupied database is rejected. The new --release-id option does not implement incremental ingestion. The old pipeline.py remains unchanged because upstream modules import it. No fresh PDF extraction, live database or embedding test was performed. The offline replay starts from frozen semantic and structured artifacts, not raw PDFs.
