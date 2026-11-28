# Architecture decision record
| Decision | Rationale / status |
|---|---|
| Separate decision, composition, recommendation | Decision authority distinct from language generation; integration pending |
| LLM semantic interpretation, not keyword rules | Handle paraphrases, French, compound needs; legacy path may still have dictionary |
| Hybrid structured + semantic RAG | Exact facts plus richer construction/claims; neither mechanism inherently more reliable |
| PostgreSQL + pgvector | User preference, local database, product-filtered retrieval |
| Product SKU mapping | One physical manufacturer model per product-level SKU; variant SKU for size/price/ATP |
| Human taxonomy approval | New material values reviewed, unknown stays UNKNOWN |
| Staged synthesis | Assessment, comparison, ranking separately validated; retain accepted intermediate results |
| Priority-aware comparisons | Ordinal priority first; numeric weights deferred; no invented customer priorities |
| Known positive over unknown | Confidence in suitability is a legitimate advantage, not proof of superior performance |
| Customer-centric value | Budget maximum not spending target; no unjustified premium |
| No commercial fallback as personalized | Fail closed when investigation/ranking invalid |
| Primary candidates first | Reduce wasted tokens; conditional alternatives deferred |
| Stage-specific context and API pacing | Reduce repeated context and rate-limit failures |
| Bundled increments | Test multiple scenarios before changing code again |

These are historical decisions or approved direction, not proof of implementation. Verify local code. Changes to these policies require owner approval.
