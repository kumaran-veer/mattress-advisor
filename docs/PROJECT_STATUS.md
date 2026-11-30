# Status at handoff — 2026-11-28
Historical checkpoint, not a local audit. Established: educational corpus, manufacturer ingestion, structured extraction, registry approvals, PostgreSQL/pgvector, commercial catalog and fulfillment tools. Composer previously implemented; Decision Agent requires further validation; integration pending.

RA-02.4.10: user confirmed 43/43 regression tests in 0.079s. Live ten-scenario evaluation: 0/10 complete, assessment 2/10, comparison 1/10, ranking 1/10 (S05 empty due to unverified exclusion), investigation normal 1/10. Prior RA-02.4.9.2 baseline 1/10 complete, assessment/comparison 4/10, ranking 1/10, investigation normal 8/10, nine commercial fallbacks. Both affected by rate limits; not fair semantic comparison. See baseline summary JSON in this package. Semantic review pending.

RA-02.5 patch delivered, installation and live execution NOT confirmed. Archive inspected: recommendation_agent.py, generalized_reasoning.py, recommendation_runtime.py, evaluation/run_recommendation_suite.py, tests/test_ra025.py. Prior assistant reported 45 tests passed, 2 blocked (MCP missing); local target 47. Claimed changes: stage context projection, shared API pacing/retries, token metrics, application-owned mandatory metadata, SKU normalization, primary candidate scope, compound decomposition, duplicate retrieval handling. Verify against actual code and tests. No DB migration intended. Embedding cache and conditional alternatives deferred. Context not strictly capped; pairwise cycles unresolved; semantic entailment not independently verified.

Next: audit installed version, run tests, confirm live budget, run exact same ten requests serially, review recurring defects. No recommendation quality acceptance yet. Do not advance to integration prematurely.

## Verified local baseline — 2026-11-28

- **Installed version: RA-02.4.10.** The four files in the delivered RA-02.4.10 archive match the workspace byte for byte. The RA-02.5 runtime and regression module are absent. The RA-02.5 archive was not found in the project, adjacent copies, Downloads or Desktop.
- **Checkpoint and tests:** The workspace arrived without Git metadata. Local branch `ra025-baseline`, checkpoint `87c5533`, captures source, tests, docs and selected evaluation inputs and summaries. Other artifacts remain in place. The documented recommendation suite passed 43/43 in 0.114 seconds using the existing Python 3.12.10 virtual environment.
- **Local dependencies:** `pip check` passed. The STDIO MCP server advertised all eight tools. A read-only connection to the configured loopback database confirmed PostgreSQL 15.20, pgvector 0.8.6, the knowledge runtime relation and an ATP function with the configured name. The ATP adapter labels its promises simulated. BigCommerce credentials are configured and the adapter uses GET requests. Test-store identity and credential scope still need confirmation.
- **Next gate:** Obtain the RA-02.5 archive and approved live limits, review the diff, install and retest, then run the exact ten cases serially after endpoint and date checks. The delivery deadline in the recorded requests is 2026-12-04. A run after that deadline requires a separately labeled date-adjusted suite. Semantic acceptance remains pending.

## RA-02.5 execution — 2026-11-28

- The owner supplied the archive and confirmed the configured BigCommerce test store. All five files applied cleanly. The delivered recommendation suite passed 47/47 before local changes. It passed 51/51 after budget and evidence regressions were added. The existing LangGraph planner tests still have two failures in both the pre-patch checkpoint and the current workspace, covering ZIP cache keys and missing checkpoint configuration.
- The original ten-case run uses `runs/ra025_live_20261128`. Review scope includes exact requirement meaning, evidence ownership and entailment, mandatory eligibility, source attribution, comparison coverage and value, in addition to structural and usage counts.
- Correction work covers repeated semantic hits across distinct queries, schema-constrained evidence identifiers, side-specific comparison references, tighter planner pacing, and an incomplete result when an unresolved mandatory requirement prevents all recommendations. No recommendation quality acceptance yet.
- The standing mandate authorizes the remaining milestones when documented gates are met, US$50 additional to the earlier US$15, at most five bundled correction cycles per milestone, and initial concurrency up to two. Serial comparisons retain the original execution design. The demo and presentation are planned for Sunday, November 29, with capstone submission due Monday, November 30.

## Recommendation quality gate — 2026-11-28

**RA-02.5 is installed and refined. Recommendation acceptance is still open.** The baseline and all five authorized correction retests are preserved. The latest build passed 56 recommendation regressions and 26 adjacent contracts. Two older planner tests fail at both the original and current checkpoints.

The fifth retest completed investigation and assessment in 10/10 cases, passed comparison in 6/9 applicable cases and produced 4/10 structurally complete nonempty results. S05 safely withheld results. Published matches had no mandatory contract violations across the six suites. The source audit still found an unsupported cooling and motion-isolation premium in S01. Revised grounding also rejected several otherwise defensible claims. The strongest structural run reached 8/10 in cycle three, with unresolved semantic defects. RA-03 and RA-04 remain gated.

The six suites recorded zero rate-limit errors and US$11.709 in conservative estimated reservations. The authorized correction-cycle limit has been reached. For the capstone demo, the execution guide contains verified replay steps for firmness and value, adjustable-base eligibility, and exclusion abstention. Another paid correction cycle requires owner approval. The next technical increment is to build source-adjudicated premium, qualified-unknown, and false-positive reviewer fixtures from the captured traces before spending on another live retest.

### Additional approved retest

Cycle six finished at 4/10 structurally complete rankings, with all ten investigations finishing. The premium review still accepted the unsupported US$1,600 S01 premium, and other cases still encountered incorrect grounding objections. The recommendation quality gate remains open. The current build passed 57 recommendation regressions and 26 adjacent contracts. Cycle six reserved an estimated US$2.135, bringing the cumulative estimate to US$13.844. The additional live authorization is exhausted.

### Local prototype

The owner approved local integration ahead of recommendation acceptance. The loopback chat routes the existing decision graph into RA-02.5, then renders the result through the composer. The prototype supports evidence cards, manufacturer sheets for mapped models, a BigCommerce test cart, demo service handoff and phone numbers, and opt-in local transcript export. A browser API live test exercised an English two-turn recommendation and a French exclusion abstention. The BigCommerce test store confirmed adding one selected variant, and the endpoint rejected an unlisted SKU. See the execution guide to launch.

### Latest approved RA-02.5 retest

Cycle seven finished all ten investigations and assessments. Five cases returned structurally complete rankings. A sixth passed structural checks while withholding all products. Semantic review identified an unsupported S01 premium and an S05 mandatory finding unsupported by its cited product passages. The quality gate remains open. After the retest, a new offline guard required a literal cited excerpt for known mandatory and exclusion assessments. The current source passed 58 recommendation tests and 30 prototype and adjacent tests. That guard still needs paid live validation. Estimated cumulative reservations including the prototype are US$16.148 against the US$20 cap.

### Product evidence and premium retest

Cycle eight ran the original ten cases with a US$3.80 reservation cap. S01 no longer elevated the unsupported US$1,600 premium. The mandatory evidence guard rejected the misattributed excerpt in S05, and S06 retained valid, quoted compatibility evidence. The quality gate **did not pass**. Investigations completed 10/10, assessments passed 8/10, comparisons passed 6/8 of cases that reached comparison, and structurally complete rankings reached 5/10. The documented thresholds are 9/10 investigations and assessments, 90% applicable comparison validation, and 8/10 structurally complete. Cumulative estimated reservations were US$18.038 after the retest. A separate US$1 process cap is available for the user's local free-form chat.

### Reviewer retest and Advisor conversation

Cycle nine completed all ten investigations and assessments and recorded 36 premium verdicts without a missing-verdict error. The quality gate **did not pass**: six of nine applicable comparisons passed, and four of ten cases returned structurally complete rankings. S05 withheld options. Contradictory or unsupported review objections and unsubstantiated premium proposals still caused safe failures. The US$20 additional authorization raises the cumulative cap to US$40. Reservations through the suite and educational smoke test total approximately US$19.98.

The free-form Advisor conversation is running on loopback port 8767 with a US$1 process cap. The exact side-sleeper question retrieved educational passages and returned a source-linked answer. The browser verified the updated masthead and cards that show documented matching attributes with expandable reasoning.

### Cycle ten and earlier catalog previews

The RA-02.5 quality gate did not pass. The original ten cases completed investigation and assessment in 10/10, validated 8/9 applicable comparisons, and returned structurally complete rankings in 7/10. S05 safely withheld results. S02 had an inconsistent comparison direction, and S10 passed comparison but failed ranking validation. The ten-case run reserved an estimated US$1.857, bringing recorded application usage estimates to about US$21.93 against the US$40 cap, excluding unused live process allowances.

The updated loopback interface at port 8768 asks for size and ZIP first and can show up to three catalog options before asking for budget or delivery date. These previews carry no personalized ranking or cart action. Final recommendations still use RA-02.5 validation. The earlier conversation remains on port 8767.

### Cycle eleven and conversational follow-up

**RA-02.5 did not pass.** The original serial suite completed investigation in 10/10 cases and assessment in 9/10. Eight of nine applicable comparisons passed, and seven of ten cases returned complete rankings. S02 passed after the comparison direction fix. S10 preserved the validated ordering but ranking explanations failed source review. S09 passed structurally but used the weight of a silk-and-fibre blend to justify a US$200 premium for a greater amount of natural material. The request did not specify a quantity and the evidence did not quantify the natural constituent. RA-03 and RA-04 remain gated.

The local conversation release preview on port 8769 reflects newly supplied preferences before asking the next question and uses the preceding question to resolve requests for clarification. The earlier loopback sessions remain available. A live smoke test verified the firmer-feel acknowledgment and the size follow-up. Recommendation and conversation changes have separate local checkpoints.

### Cycle twelve

**RA-02.5 did not pass.** The original ten cases completed investigation and assessment in 10/10. Seven of nine applicable comparisons passed, and seven cases returned complete rankings. S10 passed after revising its ranking explanation to attribute temperature regulation to the manufacturer. S09 withheld results after an equivalent-feature comparison repeatedly called the higher-priced Hush SKU the cheaper choice, before reaching premium evidence review. The targeted regression independently rejects the prior unsupported natural-material premium. S03 still lacked verified evidence for proposed shoulder-pressure premiums. RA-03 and RA-04 remain gated.

### Cycle thirteen

**RA-02.5 did not pass.** All ten investigations completed, eight assessments passed, eight of nine applicable comparisons passed, and eight cases returned structurally complete rankings. S09 correctly selected the US$999 SKU over the US$1,399 SKU when there was no documented advantage, and did not award the US$200 blend-weight premium. Some S09 rationales still loosely characterize the blend as natural. S03 and S05 withheld recommendations after assessment validation failed. S10 passed its ranking evidence review again. RA-03 and RA-04 remain gated.

### Cycle fourteen

**RA-02.5 did not pass.** The original ten investigations completed, but the trial assessment-review prompt introduced false objections across multiple cases. Only S01 passed assessment, comparison and ranking. S03 continued to blur general comfort with shoulder-pressure evidence, and the reviewer also objected to qualified uncertainty. S05 repeatedly failed to incorporate a manufacturer passage that explicitly names memory foam for the exact SKU. Both cases withheld recommendations. The workspace restores the prior assessment reviewer while retaining the tested PDF quote handling and more specific assessment instructions. That corrected checkpoint has passed offline tests and still requires live evaluation. RA-03 and RA-04 remain gated.

### Cycle fifteen and shared Composer

**RA-02.5 did not pass.** Ten investigations finished, eight assessments passed, seven of nine applicable comparisons passed, and seven rankings were structurally complete. S03 returned rankings but the comparison reviewer accepted a side-sleep listing as evidence for a shoulder-pressure premium. In S05 the corrected draft cited the proper X1 memory-foam excerpt, but later review contradicted the verified citation and the case withheld recommendations. S04 and S10 had additional validation failures. RA-03 and RA-04 remain gated.

The shared Conversational Composer now acknowledges newly captured preferences and corrections before continuing the conversation or explaining a withheld recommendation. The live preview runs on port 8770. Earlier sessions remain available.

### Cycle sixteen

**RA-02.5 did not pass.** The approved evidence redesign passed offline validation and resolved the targeted S03 and S05 defects in the original live suite. S03 assessed side sleeping and shoulder pressure independently, leaving shoulder-pressure relief unresolved. S05 retained the product-specific memory-foam finding and safely withheld recommendations. Ten investigations completed, nine assessments passed, seven of nine applicable comparisons passed, and seven rankings were structurally complete. S04 failed premium validation, and S10 failed assessment review on conflicting interpretations of catalog cooling labels and manufacturer construction. RA-03 and RA-04 remain gated.

### Cycle seventeen and Advisor voice

**RA-02.5 did not pass.** Nine investigations and assessments completed, eight of nine applicable comparisons passed, and eight rankings were structurally complete. S04 passed comparison without using cooling as the basis for a premium, but the explanation still used an unsupported comparative statement about natural materials. The live run reached its hard reservation limit during S10, leaving the cooling fix validated offline. RA-03 and RA-04 remain gated.

The Advisor uses a warmer sales-associate prompt in the Conversational Composer and educational guidance. Confirmed mattress size takes conversational precedence over an unrecognized size preference, and the storefront no longer displays educational source URLs. Internal evidence provenance is retained.

### Cycle eighteen

**RA-02.5 did not pass.** The newly authorized full live suite completed all ten investigations. Nine assessments, eight of nine applicable comparisons, and eight complete rankings passed. S10 ran without a budget interruption but failed assessment on a reviewer objection to the back-or-stomach listing and unresolved side-sleep suitability. S04 returned a complete ranking but its X2 explanation still implied that blend composition explained the higher price. S05 safely withheld recommendations. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle eighteen

S04 material explanations now come from validated findings and accepted price comparisons. S10 captured catalog evidence correctly leaves unlisted side-sleep suitability unverified while retaining separate temperature-label and construction references. The updated checkpoint passed 67 recommendation and 45 conversation checks. A new live suite remains blocked by the unallocated budget, and the previous gate result still applies.

### Cycle nineteen

**RA-02.5 did not pass.** All ten investigations finished, nine assessments passed, eight of nine applicable comparisons passed, and seven rankings were complete. S04 passed and no longer used blend weight to imply material quantity. One price explanation still referred ambiguously to “this preference” immediately after discussing cooling. S10 passed assessment and comparison, preserving verified side-sleep and cooling distinctions, but ranking review raised scope objections and the spending guard blocked a further attempt. S03 failed assessment on scope confusion between documented side-sleep fit and unverified shoulder-pressure relief. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle nineteen

Exact finding-level review and verified ranking explanations passed offline replay for S03, S04 and S10. Product cards now display the accepted ranking rationale. Live suite acceptance remains pending, and the prior gate still applies to RA-03 and RA-04.

### Cycle twenty

**RA-02.5 did not pass.** All ten investigations and assessments passed. Seven of nine applicable comparisons passed and seven cases returned complete rankings. S04 passed and named documented natural materials as the verified price basis. S03 and S10 preserved the intended assessment distinctions but stopped at premium verification. S05 safely withheld recommendations. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle twenty

The premium validator now accepts the verified listing of other sleep positions as context when the requested position remains unknown. The captured S03 and S10 verdicts passed offline replay. The full live suite remains pending budget, and the RA-02.5 gate is still open.

### Cycle twenty-one

**RA-02.5 did not pass.** All ten investigations and assessments passed. Eight of nine applicable comparisons passed and eight cases returned complete rankings. S10 passed with the exact lower-priced catalog quote while preserving unknown side-sleep suitability. S03 passed but proposed no premium in this run. S02 failed premium validation after a known medium-firmness finding was classified as unknown. S05 safely withheld recommendations. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle twenty-one

S02 now normalizes the misclassified firmness premium to direct customer fit when both product-specific firmness labels are verified and the assessments establish a strong match versus contrary fit. The captured failure passed offline replay. A full live rerun remains blocked by the unallocated budget, so RA-03 and RA-04 remain gated.

### Cycle twenty-two

**RA-02.5 did not pass.** All ten investigations and assessments passed, eight of nine applicable comparisons passed, and eight cases returned complete rankings. S02 retained both documented firmness values, but live assessment rated medium firmness as a weak fit. The direct-fit correction covered contrary fit and did not apply to this variation. S03, S04 and S10 completed. S05 safely withheld recommendations. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle twenty-two

S02's documented firmness comparison now evaluates direct fit for both weak and contrary lower-priced ratings. Both captured variants passed offline replay. The full ten-case live suite is pending budget and the previous gate remains in effect.

### Cycle twenty-three

**RA-02.5 did not pass.** S02's direct-fit correction passed live, including the weak-fit variant. All ten investigations and assessments passed, eight of nine applicable comparisons passed, and eight rankings were complete. S06 withheld recommendations after premium validation could not match a catalog-style quote to the compared product's structured firmness record. S05 safely withheld recommendations. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle twenty-three

S06 now accepts the catalog-style firmness quote when its literal value resolves to the same product's known, model-wide structured firmness record. The captured S06 failure and both S02 variants passed offline replay. A full live rerun is pending budget, so the existing gate remains in effect.

### Cycle twenty-four

**RA-02.5 did not pass.** S06 passed all live stages; the reviewer used the literal “Firm” for the Hush structured record, so that record's prefixed variant remains verified by offline replay. S02 passed comparison and withheld recommendations after ranking review objected to documented weak firmness fit. S10 withheld recommendations at assessment after objections to cooling construction versus unverified heat retention. Nine assessments, eight of nine applicable comparisons, and seven complete rankings passed. RA-03 and RA-04 remain gated.

### Offline follow-up after cycle twenty-four

S02 preserves accepted weak firmness fit in the final ranking explanation. The S10 evidence replay preserves manufacturer-described cooling design with measured heat reduction unresolved. Both fixes passed offline validation. A live ten-case run awaits budget, so RA-03 and RA-04 remain gated.

### Offline premium source binding

Premium evidence now resolves against the referenced product and exact field. Recorded failures and 48 quote, fit, and reference variations passed their offline expectations. The new reviewer contract awaits live validation; the previous RA-02.5 gate remains in effect.

### Cycle twenty-five

**RA-02.5 did not pass.** The new evidence reference and field format worked live for S02 and S06. S04 and S09 failed comparison after the reviewer supplied lower-side references with empty excerpts for unresolved findings. S10 failed assessment when grounding interpreted an explicit evidence gap as a claim of unsuitability. Ten investigations completed, nine assessments passed, six of nine applicable comparisons passed and six rankings were complete. S05 safely withheld recommendations. RA-03 and RA-04 remain gated.

### S04 and S09 offline follow-up after cycle twenty-five

S04 and S09 passed offline comparison and ranking replay using the saved catalog records and captured reviewer verdicts. Both rejected wrong-product citations, even when the other product had the same unknown material status. No paid calls were made. Live verification and the unresolved S10 assessment remain open. RA-03 and RA-04 remain gated.

### S10 offline follow-up after cycle twenty-five

The captured S10 assessment passed offline. Unlisted side-sleep suitability remains unresolved and semantic-only cooling requests now honor the distinction between design and measured performance. S04 and S09 also passed offline replay. The approved aggregate budget has about US$0.76 unallocated after active preview reservations, so the original ten-case rerun and live quality gate remain pending. RA-03 and RA-04 remain gated.

### Cycle twenty-six

**RA-02.5 did not pass.** S04 and S09 passed live through ranking. S10 passed assessment and withheld recommendations after comparison rejected two excerpt-free Hush sleep-position citations. Ten investigations and assessments passed, eight of nine applicable comparisons passed (88.9% against the 90% target), and eight rankings were complete. S05 was an expected safe abstention. The original ten cases cost an estimated US$1.570 under the US$2.50 hard cap. RA-03 and RA-04 remain gated.

### Cycle twenty-seven and next milestones

**RA-02.5 passed.** The original suite completed ten investigations and assessments, all nine applicable comparisons, and nine complete rankings. S05 withheld as expected. S04, S09 and S10 passed live semantic review of their published premiums. S10 used product-owned blank fields as uncertainty, and its measured cooling remained unverified. The US$1.383 estimate was within the US$2.50 cap and cumulative recorded usage is US$54.709 of US$65.

RA-03 is underway with the twenty-case acceptance matrix in [RA03_ACCEPTANCE.md](RA03_ACCEPTANCE.md). Internal priority-comparison wording remains an acceptance review item. The additional paid suite and semantic acceptance are pending. RA-04 preparation verified 62 offline checks of the existing prototype, Decision Agent and Composer. Formal integration acceptance follows RA-03.

### RA-03 first live acceptance result

**RA-03 did not pass.** Five of ten new cases returned complete rankings, three correctly withheld recommendations, and two failed evidence review. A14 and A19 were blocked by conflicting interpretations of verified sources. S07 and S08 preserved reversed priorities but retained unsupported internal comparison claims. No published mandatory or citation ownership violations were found. Estimated spend was US$1.565 under the US$2.50 cap, with US$56.274 cumulative recorded. RA-04 and demo verification await RA-03 acceptance. See [RA03_ACCEPTANCE.md](RA03_ACCEPTANCE.md).

### 2026-11-29 RA-03 correction result

**RA-03 remains open.** A14, S07 and S08 passed live. A19 passed all 24 assessment findings on targeted live verification, then withheld recommendations after premium-pair validation failed. Estimated spend was US$2.305 of US$2.50, with US$58.579 cumulative recorded. Formal RA-04 and demo verification remain gated. See [RA03_ACCEPTANCE.md](RA03_ACCEPTANCE.md).

### 2026-11-29 exact-pair retest

**RA-03 remains open.** S07 and S08 passed live. A19's pair ownership checks worked, but the ranking cycle and a later wrong-field citation prevented a completed ranking. A14's edge comparison passed offline after a live regression. The current retest cost an estimated US$2.401 of US$2.50 and cumulative usage is US$60.981 of US$65. RA-04 and demo verification remain gated.

### 2026-11-29 acceptance and local demo

**RA-03 passed.** All ten expanded cases and both priority controls met their evidence-based expectations. Seven expanded cases ranked and three correctly withheld. A14 and A19 both passed semantic review. Cycle five cost an estimated US$1.499, with US$64.938 cumulative recorded against US$72.50 authorized.

**RA-04 local verification passed.** The 62 targeted integration and conversation checks passed. The captured demo served English firmness and adjustable-base recommendations with product images and expandable reasons, plus a French memory-foam abstention. Browser checks confirmed matched attributes, expanded product evidence and the customer-service fallback with simulated store contacts. New free-form provider calls and a live test-cart write were outside this demo check. A replay-only instance was started on loopback port 8772.

### Live catalog UI

The loopback advisor at port 8773 accepts free-form turns through the live graph and has a US$1 process cap. The conversation page uses a larger composer and a product carousel. Images prefer the exact BigCommerce variant and fall back to the same BigCommerce parent product when a variant image is absent. Card specifications come from BigCommerce. Captured controls, transcript export and diagnostics are absent from the customer page.

### Shopper-facing recommendation explanation

The live preview presents verified ranking reasons and preference evidence gaps in the recommendation reply. A read-only test confirmed both Serta King variants are listed within the US$3,700 budget and have zero available units in simulated fulfillment for ZIP 77479 by December 13. The manufacturer record confirms the Hush Graph Iced 1 is firm. The available evidence does not establish side-sleeper suitability.

The US$4,000 King diagnostic replay exposed truncated premium-verdict output and then invalid firmness citations. The reviewer output limit now scales with required verdicts. Verified firmness references are constrained to each product's exact field in the review schema. Offline regressions passed. The bounded live run returned no verified recommendations before the preview allowance stopped it.

The subsequent original five-turn US$4,000 King replay passed assessment, comparison, and ranking with three verified results and no logged validation errors. The recommendation explicitly disclosed the top pick's medium firmness as a mismatch with the requested firm feel.

The live four-turn back-sleeper replay passed all recommendation stages after deriving firmness comparison from verified fields. It returned three recommendations and no verified stretch alternatives. The updated preview runs on port 8795.

The prototype now offers more verified primary matches beyond the three featured cards. Brand variety breaks verified fit, price, and delivery ties. Live verification showed seven verified primary matches and a separate over-budget alternative on port 8796.

The preview supports strict and preferred requests for documented manufacturer brands. Three live Serta cases verified strict filtering, mixed-brand preferences, and an explicit no-match response. The current local preview is on port 8800.

The hosted preview on port 8804 includes model-specific cost estimates, batched evidence retrieval, and a price-ordering path for verified requests without comfort preferences. The live King and Serta checks passed. Preference-heavy comparison shortlisting remains pending.

Application-only acceptance on November 30 passed 240 of 241 offline tests. Live RAG, catalog paging, firm King recommendations, Serta filtering and widening, and exact-SKU test-cart handoff worked. Medium-firm intake retained the preference, but comparison rejected documented conflicting firmness evidence. Application acceptance remains open. The BigCommerce guest gate prevented visual inspection of the cart contents, which the cart API verified.

The evidence-first shortlist and host-verified neutral comparisons passed targeted offline and live King checks. The demo retained its featured, more, and budget-alternative cards and reduced model comparisons from 21 to nine. Wider live acceptance remains pending.

The wider shortlist check passed live Serta-only filtering. Medium-firm comparison grounding remains inconsistent, and mandatory adjustable-base verification passed once and withheld recommendations on repeat. The process guard prevented a further medium-firm recommendation call. Wider semantic acceptance and a positive live premium case remain open.

The wider shortlist acceptance gate passed on retest. The medium-firm King case returned verified shopping options with partial firmness fit, every displayed adjustable-base match had scoped compatibility evidence, and both the mandatory and dedicated premium cases validated the US$400 Hush 2 versus Hush 1 tradeoff. The earlier Serta-only pass completes the requested coverage. This retest did not rerun the entire application acceptance suite.

The live shortlist preview is running at http://127.0.0.1:8810/. Four shopping turns verified the US$199-over-budget Kingsdown X2 in Good Alternatives, Add to Cart, and the exact King variant in the BigCommerce guest test cart.
