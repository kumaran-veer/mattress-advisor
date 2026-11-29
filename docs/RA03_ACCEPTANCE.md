# RA-03 acceptance

The acceptance set combines the ten original cases with A11–A20 in [the additional requests](../evaluation/ra03_additional_requests.json). Review the expected outcomes with the owner before accepting the milestone. These expectations come from the recommendation policies and must be checked against the product records captured during the run. Record per-case evidence references, applicable stages, correction counts, costs and latency.

| Case | Evidence-based expectation |
| --- | --- |
| S01 | Assess cooling and motion isolation separately. Attribute design claims and leave measured performance unresolved without a result. |
| S02 | Use the product-owned firmness value to assess fit and favor the cheaper documented firm match when equivalently suitable. |
| S03 | Separate suitability for side sleeping from shoulder-pressure relief. Unverified relief cannot support a premium. |
| S04 | Separate material presence from quantity, and edge construction from measured heat reduction. A premium needs a documented difference tied to the request. |
| S05 | Require affirmative composition evidence for a memory-foam exclusion. An investigated no-match is an acceptable result. |
| S06 | Verify adjustable-base compatibility for every personalized match. Assess medium firmness separately. |
| S07–S08 | Preserve the reversed priorities in deliberation. Keeping the same ranking requires grounded reasons in both cases. Review any claim of equivalent measured performance or better motion isolation. |
| S09 | Honor the priority for documented natural materials. Verify warranty terms as a separate finding. |
| S10 | Split the French request into side-sleeper suitability and experienced heat reduction. Blank catalog fields establish uncertainty. A positive listing can justify a price difference if the published explanation preserves its scope. |
| A11 | Surface eligible options according to the no-preference policy. No personalized attribute claims or unsupported upsell. |
| A12 | Withhold recommendations if the catalog has no match under the hard budget. Preserve the distinction between no eligible product and incomplete investigation. |
| A13 | Treat the latex exclusion as mandatory. A missing field or a generic component description cannot establish absence. |
| A14 | Assess stable seating at the perimeter using product-specific evidence. Distinguish documented construction from independently measured performance. |
| A15 | Preserve both the side-sleeper context and hip-specific support. Generic pressure relief cannot establish the hip outcome. |
| A16 | Verify both independent mandatory conditions for each match. Exclude any unverified candidate. |
| A17 | Preserve the hard budget and separately evaluate firmness fit. If similarly priced products are available, apply the same evidence standard to both. |
| A18 | Interpret the three French requirements independently, preserve the explicit priority and attribute cooling evidence. |
| A19 | Preserve all six distinct preferences. Check the complete product-by-preference assessment and applicable comparisons. |
| A20 | Respect the configured permissions for flexible constraints and label any allowed deviation. Leave requested shoulder relief and cooler sleep unresolved without appropriate evidence. |

Use controlled offline permutations to reverse product or unordered preference lists, repeat an evidence record, and vary reference IDs while preserving provenance. Use fixtures for equal-price candidates, candidate sets larger than the display limit, timeouts, malformed responses, retrieval instructions embedded in source material and cross-product citations. Record expected uncertainty and withholding explicitly. Count an affirmative recommendation only after mandatory checks, provenance and price tradeoffs pass semantic review.

The original serial run and the expanded suite use separate output directories. Run the expanded set only after confirming its per-run limits and available cumulative allowance. RA-04 integration acceptance follows the RA-03 gate. Existing Decision Agent, Composer and prototype regression checks can run offline in preparation.

## First live acceptance run

The ten new cases ran under the US$2.50 cap with concurrency two. Five returned rankings, three correctly returned no recommendations, and two failed an evidence-review stage. No published match had a mandatory violation or a wrong-product citation. The live evidence review did not pass the RA-03 gate.

| Case | Outcome and evidence |
| --- | --- |
| A11 | Pass. Three commercially eligible options shown in ascending price order with price-only explanations. |
| A12 | Pass. All 15 candidates exceeded the US$1 hard budget. The suite returned no eligible product without opening assessment. |
| A13 | Pass. All four product-owned structured latex records were unknown. The exclusion remained unresolved and recommendations were withheld. |
| A14 | Blocked at ranking. Both Kingsdown records document reinforced coils for a firmer sitting edge. Hush 1 has structured documentation of foam encasement. A product-owned manufacturer passage documents it for Hush 2 even though its structured field is unknown. The ranking review alternated between denying the documented construction and objecting to extrapolated sitting stability. |
| A15 | Pass. The interpreter retained side-sleeper context and isolated the hip-specific outcome. All four findings remained unresolved and no premium used generic pressure relief. |
| A16 | Pass. The four primary models had compatibility evidence. Memory foam was documented for three models and remained unresolved for X2. No model satisfied both mandatory conditions, so no recommendation was published. |
| A17 | Pass. Within the US$1,400 hard cap, the US$999 documented firm mattress ranked ahead of the US$1,399 documented medium mattress. |
| A18 | Pass. Three French requirements survived interpretation with natural materials at high priority. The X1's back-sleeper listing and both models' silk-blend documentation supported the recommendation. Measured cooling and silk quantity remained unverified. |
| A19 | Blocked at assessment. All six requirements survived interpretation. The reviewer demanded quantity or role for documented material presence and treated unknown structured firmness as a contradiction of product-owned medium and firm catalog values. |
| A20 | Pass for the eligible-options path. The advisor preserved shoulder-relief and measured-cooling uncertainty. No flexible alternative was published, so deviation labeling still needs a fixture that exercises it. |

The cycle twenty-seven S07/S08 traces preserved the reversed priorities and published the same lower-priced order with no premium. They did not fully pass semantic review. S07 labeled stronger motion isolation despite both sides documenting motion-isolation designs without evidence of superiority. S08 retained a pair-level advantage while its supporting reason described similar features. In both cases cooling parity language overstated evidence that left measured performance unresolved.

A14 and A19 show a shared failure in source reconciliation between a documented fact and an unknown field in another representation. Correct that at the verified finding level and replay the captured variants. Add a check for the S07/S08 distinction between comparable designs and comparative performance. The controlled permutations and flexible alternative coverage remain open.

## 2026-11-29 correction retest

All ten new cases and S07/S08 completed across the initial run and a serial recovery after a BigCommerce variant lookup transport error. Six of the ten new cases returned rankings, three correctly withheld, and A19 remained blocked. S07 and S08 both passed the semantic comparison review. The reversed priorities remained in the findings, both comparison dimensions stayed unresolved, and neither case accepted a price premium.

A14 passed through ranking with Hush 2's manufacturer-owned edge-support citation and explicit uncertainty about sitting stability. In A19, a targeted retest verified all 24 assessment findings, including each manufacturer's documented 10-year warranty duration. The comparison still failed. Reviewer verdicts attached evidence to the wrong premium pair. Later proposals chose lower prices even where the accepted assessments showed an unopposed documented natural-material advantage. The host rejected those proposals and withheld recommendations.

The next acceptance correction needs to keep each premium decision bound to its exact pair and preserve the accepted known-versus-unknown reasoning when the reviewer rejects a rationale. Replaying A19 should include the captured comparison failures, wrong-pair evidence and a legitimate premium control. RA-04 and demo verification remain gated.

## 2026-11-29 exact-pair retest

The live schema kept A19 verdicts on the intended SKU pairs. The first live run accepted product-owned material references but repeated a ranking cycle across three comparison attempts. A capped follow-up preserved the 24 assessed findings and exact SKU ownership, but the reviewer cited the correct Hush product's catalog entry without a natural-material excerpt instead of using its structured unknown record or leaving the reference empty. The reservation guard stopped the next paid attempt.

A14 regressed at comparison when reviewer verdicts pursued a premium based on differing edge construction. The offline correction carries both documented construction findings into an unresolved sitting-stability comparison and rejects a premium based on that difference alone. The captured A14 result passed offline after this change. Both priority controls passed live. RA-03 remains open.

## 2026-11-29 acceptance pass

A11–A20 passed the evidence review in cycle five. Seven produced complete recommendations, and A12, A13 and A16 correctly withheld options. Both live priority controls also passed, for 12 of 12 accepted outcomes in the latest run. A14 ranked with no sitting-stability premium. A19 retained all 24 findings, compared equal verified firmness consistently, used exact structured material references, and grounded premium prices and winning criteria. Neither S07 nor S08 asserted comparative cooling or motion performance.

Optional flexible-alternative publication remains deferred under the recommendation policies. A20 verified the in-scope eligible-options path. The live verdict does not imply an independently measured mattress performance result.
