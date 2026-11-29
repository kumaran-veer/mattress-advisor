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

### RA-02.5 evidence-to-decision boundary

The owner approved this change on November 28, 2026. The semantic interpreter identifies separate outcomes and can name the body region a particular benefit must address. Assessment and premium review must point to literal, product-scoped evidence that covers the declared region. The absence of appropriate evidence leaves that outcome unresolved. General suitability can still be assessed independently.

For a memory-foam exclusion, an explicit affirmative layer description in a product-owned manufacturer record becomes a verified finding. The finding retains the SKU, requirement ID, quote and evidence reference. It can exclude a product. Generic foam and missing documentation cannot establish that a product is free of memory foam. Unresolved exclusion findings remain ineligible. Other claims still pass through the existing grounding review, and the host continues to enforce mandatory eligibility and ranking order.

### Premium source binding

Premium verdicts now identify a record and field for each product side. The host resolves known model-wide firmness and catalog sleep-position fields within the cited product and requirement scope. Equivalent firmness quote formatting and a field-only citation resolve to the same value. Free-form evidence still requires a literal excerpt from the selected record. For an explicit single firmness preference, the host derives direct fit from the verified product values. Older captured verdicts remain replayable by resolving their exact quotes against the assessment's product-owned references.
