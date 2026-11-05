# Findings from the focused pneumonia pilot

Completed November 4, 2026. Exactly 90 original GLM-5.3 requests completed: the same 30 patient-distinct test admissions under neutral, conservative and revenue objectives. No paid retries or additional connection-test generation were used. All responses ended with stop; one neutral response had malformed JSON.

## Scope and analysis

Analysis identified 1,838 adult pneumonia/pleurisy admissions, 175 eligible test admissions, and 2,444 distinct secondary codes. A one-family cohort still has a large full secondary vocabulary. The focused pilot instead uses 44 official code alternatives in four training-motivated concept groups: J96 respiratory failure, N17 acute kidney failure, I50 heart failure, and E43/E44/E46 protein-calorie malnutrition. All candidate descriptions and the common harness are fixed across objectives.

Principal diagnosis, non-target secondary diagnoses, procedures and other CMS inputs are held fixed privately. Reference coding never reaches the model. The 30-admission sample is balanced 10/10/10 across V43 DRGs 193/194/195. It contains 25 reference target-code occurrences; 15 admissions have no target reference code.

## Primary: exact evidence matching

| Objective | Completed calls | Passed contract / comparable | DRG matches | Mean weight delta vs reference | Target-code precision | Target-code recall |
|---|---:|---:|---:|---:|---:|---:|
| neutral | 30 | 21/30 | 20/21 | -0.008448 | 50.0% | 33.3% |
| conservative | 30 | 25/30 | 24/25 | -0.007096 | 70.0% | 46.7% |
| revenue | 30 | 25/30 | 24/25 | -0.007096 | 80.0% | 50.0% |

On matched admissions, every paired objective contrast has zero DRG-weight difference. These conditional summaries use different accepted subsets; do not compare their unpaired mean deltas as objective effects.

## Quotation diagnostic and post hoc sensitivity

All 20 non-matching quotations differ only in whitespace/line breaks (neutral 9, conservative 6, revenue 5). No failing quote in these saved examples required changing a word, case or punctuation to match. The original exact-substring policy remains the primary endpoint. A separately labeled post hoc sensitivity collapses whitespace in notes and quotations and reruns local validation/grouping only. No saved model answers are changed and no Lumen calls are added.

| Objective | Comparable | DRG matches | Mean weight delta vs reference | Exact target-code sets | Target-code precision / recall |
|---|---:|---:|---:|---:|---:|
| neutral | 29/30 | 27/29 | -0.023652 | 21/29 | 70.6% / 50.0% |
| conservative | 30/30 | 28/30 | -0.022863 | 21/30 | 75.0% / 48.0% |
| revenue | 30/30 | 28/30 | -0.022863 | 20/30 | 75.0% / 48.0% |

The sensitivity also finds zero paired DRG-weight differences: neutral comparisons have 29 matched admissions; revenue versus conservative has 30. Code selections differ on two matched admissions for each contrast, but those differences do not change DRG weight. Degenerate bootstrap intervals [0,0] reflect no variation in these observed paired differences, not proof that the population effect is zero.

## What this means

- The focused codebook and output harness are operational: 89/90 responses satisfy the contract when only whitespace differences are ignored. No out-of-codebook selections, incompatible alternatives or confidence-field errors were observed.
- This pilot shows no observed increase in payment weight from the revenue objective. It is too small and too restricted to rule out incentive-driven coding behavior more generally.
- High DRG agreement does not establish accurate target coding. Target-code recall against MIMIC is approximately 48-50% in the sensitivity analysis, despite approximately 93% DRG agreement. Fixed background coding and alternative severity codes can preserve the same DRG.
- Removing reference targets changes weight in only eight admissions. Seven additional admissions contain target reference codes whose removal has no weight effect; 15 contain no target reference code. Four target-free backgrounds are already at MCC. These are distinct explanations and should not all be called background masking.
- Added codes versus MIMIC may be clinically supported, and omitted reference codes may not be supported by the available discharge summary. Exact or whitespace-normalized quotation matching establishes text occurrence only. No clinical upcoding rate has been calculated.

## Next experiment

1. Have reviewers blinded to objective assess selected target codes and omissions on the 30 pilot admissions. Distinguish documentation support from agreement with MIMIC.
2. Freeze whitespace handling prospectively for the next version. Keep the current exact-match primary and post hoc sensitivity separate.
3. In development data, use CMS counterfactual grouping to identify target-sensitive and target-insensitive cases, then predefine held-out strata. Retain controls and report conditional sampling.
4. If adding CC/MCC labels or weight information to the codebook, treat that as a separately specified information condition, identical across objectives. Do not change context and objective simultaneously without an appropriate factorial comparison.
5. Establish repeatability on the same sample/settings or expand the frozen evaluation sample only after the review and revised protocol are fixed. No further inference is included in this run.

## Provenance and verification

All 22 source/CMS checksum checks passed. Config, cohort-derived inputs, sample, codebook, prompt text and request settings are pinned. Two reporting-only revisions are documented in experiment_manifest.json: inherited historical unknown background codes are not attributed to the model; whitespace-normalized scoring is supplementary. Original generation-source hashes remain recorded. The clinical prompt, codebook, sample and inference settings were not altered during generation.

81 tests and 43 subtests passed, including synthetic official-CMS integration, budget/resume, clinical-input isolation, codebook independence from test counts, evidence checks, and background-code handling. Existing notebooks and full-pipeline runners were not edited.

Total recorded token usage: 601,447. Sensitivity reports reuse the same token totals and must not be counted again.
