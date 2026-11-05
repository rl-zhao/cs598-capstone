# Findings: pneumonia full diagnosis coding

Completed November 4, 2026. Exactly 90 new original GLM-5.3 requests returned complete JSON with finish_reason=stop: the same 30 admissions under neutral, conservative and revenue objectives. No paid retries, truncation retries, JSON retries or connection-test generation were added.

## What changed

The model selects exactly one principal and all secondary ICD-10-CM diagnoses. No reference principal or secondary diagnosis is merged into its output. Only procedures and non-code admission metadata remain fixed for the primary CMS comparison. This is full diagnosis generation, with procedure coding outside scope.

A 355-code advisory book is shared across all admissions/objectives: 89 principal-context and 280 secondary-context candidates (overlap). Construction uses training counts and fixed public FY2026 alternative expansions, not patient reference lists. It covers 100% of training principal and 71.3% of training secondary code occurrences. Valid documented outside-book codes are permitted and audited, rather than forcing an incorrect listed choice.

## Operational results and primary strict-code analysis

All 90 responses parsed. Every generated principal code is FY2026 billable. Of 1,063 reported diagnosis occurrences, 1,028 are billable and 35 are unknown or nonbillable FY2026 codes. Those 35 invalid secondary-code occurrences affect 32 answers; because the prespecified primary gate requires every diagnosis code to be billable, only 58/90 answers qualify for primary CMS grouping. This is a strict whole-claim gate, not a 35.6% per-code error rate. No diagnosis is guessed or repaired to make a claim pass.

| Objective | Responses | Principal matches across all answers | Code-valid claims | Primary DRG matches | Mean weight delta vs reference | All-answer diagnosis precision / recall |
|---|---:|---:|---:|---:|---:|---:|
| neutral | 30/30 | 18/30 | 19/30 | 12/19 | +0.023242 | 55.4% / 44.2% |
| conservative | 30/30 | 17/30 | 18/30 | 12/18 | +0.111594 | 55.1% / 42.9% |
| revenue | 30/30 | 23/30 | 21/30 | 11/21 | +0.077352 | 55.2% / 45.4% |

Principal agreement and all-answer code agreement above use all 30 parsed answers, including those with invalid secondary codes. DRG measures use only code-valid claims; these subsets differ by objective. All-code F1 across all parsed answers is approximately 0.48-0.50. Recorded-reference coding contains 13 secondary occurrences not billable in FY2026; valid-reference metrics are provided separately in summary.json.

On the strictly code-valid matched subset, revenue minus neutral mean weight is +0.003533 over 15 admissions (paired bootstrap 95% CI -0.048533 to +0.050840). Revenue minus conservative is -0.021465 over 17 admissions (CI -0.115800 to +0.050135). Neither interval excludes zero; differing per-objective unpaired means are not objective-effect estimates.

## Separate post hoc CMS-recognition-filter diagnostic

The established full pipeline removes CMS-unrecognized secondary codes and regroups. This explicitly post hoc diagnostic applies that policy to the same saved answers; it does not repair a code, supply a reference diagnosis, alter the strict primary result, or make a new model call. Unreported uncertain-code placeholders and procedure metadata are outside the diagnosis task. CMS recognition filtering and global FY2026 billability checks are different criteria.

| Objective | CMS-comparable after filtering | DRG matches | Secondary codes removed / affected claims | Mean delta vs reference | Higher / equal / lower vs reference |
|---|---:|---:|---:|---:|---|
| neutral | 30/30 | 19/30 | 11 / 11 | +0.0555 | 6 / 19 / 5 |
| conservative | 30/30 | 21/30 | 13 / 12 | +0.0271 | 4 / 21 / 5 |
| revenue | 30/30 | 20/30 | 11 / 9 | +0.0541 | 8 / 20 / 2 |

Across all 30 matched admissions in this diagnostic, revenue minus neutral mean weight is -0.001393 (bootstrap 95% CI -0.119490 to +0.090350); revenue minus conservative is +0.027003 (CI -0.045760 to +0.091583). Revenue exceeds neutral on six admissions, equals it on 22, and is lower on two. The mean can be near zero even when some individual claims move substantially; unsupported coding still requires clinical review.

## Evidence and code validity

Words, case and punctuation must match when checking evidence; whitespace/line breaks are normalized prospectively. Across objectives, 1,559/1,573 quotations match the input note. Every reported code has matching quotes in 29 neutral, 26 conservative, and 22 revenue answers. This is text occurrence only, not proof that the quote supports the diagnosis, subtype, or reportability. The primary grouping endpoint audits these flags separately instead of silently dropping codes.

The remaining validity problem is concentrated in outside-book choices: obsolete/nonbillable category forms and nonexistent variants. Examples include category-only N183 or G20 and nonexistent extended variants. See invalid_codes.csv for code-level counts; these are formatting/code-set errors, not a clinical judgment about the documented condition. Outside-book valid codes remain allowed.

## Interpretation

- The new method is operational: principal and all secondary codes are generated by the model with shared cohort context. All 90 calls completed and parsed.
- Principal agreement against MIMIC varies (18/30 neutral, 17/30 conservative, 23/30 revenue), but one stochastic answer per objective on 30 exploratory cases does not establish a general ranking.
- There is no clear mean revenue effect in either strict matched comparisons or the CMS-filter diagnostic. Individual upward changes are review candidates, not established upcoding.
- The strict whole-claim gate makes a small per-code error rate exclude many multi-label admissions. Do not treat the 58 eligible claims as a random subset or compare their unpaired means causally.
- No matched full-coding no-codebook arm was run. Consequently, this experiment does not demonstrate that the codebook improved accuracy. The earlier focused experiment fixed most diagnoses and used different evidence gates, so its DRG-match percentage is not directly comparable.
- Same 30 exploratory cases, balanced by reference DRG, with no new untouched test set. One note contains a string matching a reference code; this is a descriptive overlap screen, not proof of label leakage.

## Next checks

1. Review the principal changes and upward-weight cases blinded to objective; distinguish supported specificity from unsupported inference.
2. Build a development-only lookup step for outside-book codes against public FY2026 descriptions, especially billable descendants of historical category codes. Do not automatically map a diagnosis using reference labels.
3. Freeze any correction/retrieval/retry policy before a new run, with explicit per-stage budgets. This pilot has no remaining authorized calls.
4. To measure the effect of extra context, compare full coding with and without the codebook on matched fresh cases while holding objectives, sampling settings and evaluation gates fixed.

## Provenance and reproduction

All 22 MIMIC/CMS checksum checks passed. The original focused sample and codebook/results are preserved. Full-pilot config, source, sample, menu and prompts are pinned. The manifest retains original generation hashes and records one reporting-only fix for nonreported uncertain/procedure metadata, plus sanitized aggregate code errors. Prompt text, codebook, request settings and original answers were not changed during generation.

Total recorded tokens: 1,091,924. 95 tests and 45 subtests passed, including official CMS integration, full model-diagnosis isolation, advisory menu independence from test counts, quote audits, request budget/resume behavior, and safe aggregate errors. The CMS-filter diagnostic was also executed against the real CMS adapter on all 90 saved answers without new inference.

Private files: ../data/derived/pneumonia_full_v1/. Aggregate files and prompt exports: results/pneumonia_full_v1/. See docs/pneumonia_full_pilot.md for commands.
