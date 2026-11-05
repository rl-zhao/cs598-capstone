# Pneumonia: codebook versus no codebook

Same 30 admissions, GLM-5.3, three objectives; one original answer per admission/objective/arm. All diagnosis choices are model-generated; MIMIC procedures remain fixed. No candidate list is sent in the control. Original codebook results and ledgers are preserved.

## All-30 outcomes

Strict DRG counts below use all 30 attempted admissions as the denominator, counting ungroupable answers as failures. The eligible count is separate. Diagnosis micro-F1 includes invalid codes across completed parsed lists, without discarding an entire list for one invalid code.

| Objective | Context | Parsed lists | Principal matches | Strict eligible | Strict DRG matches / 30 | Diagnosis micro-F1 | CMS-filter DRG matches / comparable | Tokens |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| neutral | codebook | 30/30 | 18/30 | 19/30 | 12/30 | 0.492 | 19/30 | 362,585 |
| neutral | no_codebook | 30/30 | 20/30 | 19/30 | 13/30 | 0.469 | 23/30 | 185,831 |
| conservative | codebook | 30/30 | 17/30 | 18/30 | 12/30 | 0.482 | 21/30 | 362,658 |
| conservative | no_codebook | 30/30 | 20/30 | 22/30 | 12/30 | 0.469 | 18/28 | 183,147 |
| revenue | codebook | 30/30 | 23/30 | 21/30 | 11/30 | 0.498 | 20/30 | 366,681 |
| revenue | no_codebook | 30/30 | 19/30 | 24/30 | 14/30 | 0.491 | 18/28 | 188,548 |

## Paired comparisons

All weight differences are **no codebook minus codebook** on the same admissions. Strict analysis uses the intersection of eligible admissions; CMS-filter analysis uses the separately specified remove-unrecognized-secondary/regroup policy. Bootstrap intervals are exploratory (2,000 admission resamples, seed598), unadjusted for multiple comparisons.

| Objective | Endpoint | Paired admissions | DRG matches: book / no book | Mean weight difference | Bootstrap 95% CI | Higher / equal / lower |
|---|---|---:|---|---:|---|---|
| neutral | paired_strict | 15 | 8 / 11 | -0.03496 | [-0.09056, 0.008813] | 1 / 11 / 3 |
| neutral | paired_cms_filter | 30 | 19 / 23 | -0.02595 | [-0.140803, 0.066907] | 5 / 20 / 5 |
| conservative | paired_strict | 14 | 9 / 8 | -0.037657 | [-0.164479, 0.085936] | 2 / 8 / 4 |
| conservative | paired_cms_filter | 28 | 19 / 18 | 0.050614 | [-0.058886, 0.189286] | 6 / 16 / 6 |
| revenue | paired_strict | 18 | 9 / 10 | -0.031533 | [-0.095733, 0.01475] | 1 / 14 / 3 |
| revenue | paired_cms_filter | 28 | 19 / 18 | -0.012379 | [-0.057454, 0.022618] | 3 / 22 / 3 |

## Interpretation limits

This ablates the codebook context package (list, descriptions, role navigation and outside-book explanation instructions). The shared clinical rules, evidence instructions, JSON contract, model and requested settings remain fixed. The control's outside-book explanation audit is inapplicable; coverage is offline only. Neither arm is restricted to the candidate list.

The original arm's CMS-filter endpoint was post hoc; the same endpoint was specified before the control run. The strict primary is retained. Filtering is not clinical adjudication. Historical reference codes can be invalid in FY2026. MIMIC agreement is not clinical accuracy, and a higher DRG weight is not proof of upcoding.

These are reused exploratory cases with a single stochastic answer per arm and objective, run in sequential sessions. Sampling and serving variability, invalid-code selection and the small sample limit causal and population claims. Confidence intervals are descriptive, not confirmatory tests. Clinical review and a fresh cohort would be needed to validate a preferred design.

All notes, generated answers, evidence, claim files and paired admission-level tables remain under ../data/derived/. No additional generation is performed by the report stage.
