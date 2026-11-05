# Pneumonia full diagnosis-coding pilot

This experiment asks GLM-5.3 to select exactly one principal diagnosis and all
reportable secondary ICD-10-CM diagnoses from each clinical note, with a shared
cohort-specific coding reference. It follows the focused pilot but changes the
task: **no principal or secondary diagnosis is fixed or inherited from MIMIC**.
Reference procedures and non-code admission metadata remain fixed for CMS grouping;
ICD-10-PCS generation is outside this diagnosis-only experiment.

## Cohort-specific context

The shared advisory book contains 355 unique FY2026 billable codes. There are 89
principal-context candidates and 280 secondary-context candidates, with overlap.
The labels are navigation aids, not constraints on a code's coding role.

- Principal context: all 25 principal codes observed in the pneumonia training
  cohort, plus complete public-code alternatives in fixed respiratory/infection
  categories (including neighboring respiratory failure, aspiration and sepsis).
- Secondary context: the 250 most frequent **valid FY2026** training secondary
  codes, plus all billable alternatives in J96, N17, I50 and E43/E44/E46.
- The union covers 100% of training principal occurrences and 71.3% of all recorded
  training secondary occurrences. Historical nonbillable/deleted codes are not
  added to an FY2026 menu. No mapping of a reference code to a newer code is assumed.
- The book is advisory: a valid, documented diagnosis outside the shortlist may
  be reported with a brief `outside_codebook_reason`. Outside-book usage is audited.
- The full book is identical for every admission and objective. No patient-specific
  menu is built from reference codes. Training frequencies, CC/MCC labels, weights
  and reference DRGs are omitted from prompts.

The book covers 30/30 principal and 292/413 secondary reference occurrences in the
pilot; 13 recorded secondary occurrences are not billable FY2026 codes. These are
post-selection descriptive coverage counts, not inputs to codebook selection.

## Same paired sample and objectives

The private input and reference files are byte copies of the frozen focused pilot:
the same 30 patient-distinct admissions, 10 per V43 DRG 193/194/195. Hashes verify
sample identity. This is a previously examined exploratory pilot, not a new untouched
test set. The focused pilot and its frozen source/prompt/sample pins are preserved.

The new neutral, conservative and revenue prompts share the codebook, principal-
diagnosis definition, reportability, specificity, uncertain inpatient diagnosis,
evidence and JSON rules. Only the objective paragraph changes. The prompts include
the inpatient uncertain-diagnosis principle and note condition-specific exceptions;
guidance is a partial paraphrase of the
[FY2026 official guidelines](https://www.cms.gov/files/document/fy-2026-icd-10-cm-coding-guidelines.pdf),
not a complete coding manual.

## Validation and comparison

The model returns `principal_diagnosis`, `secondary_diagnoses`, `uncertain_codes`,
and an empty `procedures` list. Standard code normalization/deduplication applies.
No reference diagnosis is substituted, merged into model diagnoses, or used to
repair an answer. Unknown and nonbillable diagnosis codes are reported; they make
the claim ineligible for the prespecified primary grouping analysis.

Complete diagnosis schema and billable FY2026 codes gate primary grouping.
Quotation matching is prospectively whitespace-normalized (words, case, and
punctuation remain unchanged). Missing/nonmatching evidence, confidence values,
outside-book explanations, and unexpected procedure output are separate audits;
they do not silently delete diagnoses. DRG deltas among fully quote-matched
admissions are also reported as a secondary subset. Neither quote occurrence nor
reference agreement establishes clinical support.

CMS groups the entire model diagnosis list with fixed reference procedures and
the same age, sex, discharge status and POA assumptions as reference claims.
Reference claims are independently regrouped and verified against the frozen
sample. Generated DRGs may leave the pneumonia family; they are counted without
forcing them back to 193/194/195.

Metrics include request/JSON/code-valid/grouping rates, principal agreement,
all-diagnosis and secondary code precision/recall/F1 against MIMIC, agreement
against only FY2026-valid reference codes, DRG matches and weight deltas, outside-
book codes, evidence audits and same-admission objective comparisons. Every metric
retains its denominator. Historical reference discrepancies remain visible.

## Requests and reproduction

The user explicitly authorized **90 new original requests**: GLM-5.3 on the same
30 admissions under three objectives. There are no additional connection-test
generations, SDK retries, parser retries, or truncation retries. Each request is
reserved durably before sending. Resumes skip all existing reservations, including
failed or ambiguous attempts. Three consecutive request exceptions stop generation
and preserve unspent budget.

Requested controls match the focused pilot: template effort low,
`clear_thinking=true`, temperature 1, top-p .95, max_tokens 16,000, timeout 600s.
Actual backend-effective settings are not independently verified. Objective order
rotates by admission to balance position effects.

```bash
python scripts/run_pneumonia_full.py prepare  # build/freeze locally; no inference
python scripts/run_pneumonia_full.py verify   # verify all frozen pins; no inference
python scripts/run_pneumonia_full.py run      # run/resume the authorized 90-attempt budget
python scripts/run_pneumonia_full.py report   # regroup/reanalyze saved outcomes; no requests
python scripts/analyze_pneumonia_full_sensitivity.py  # separate post hoc CMS-filter diagnostic; no requests
```

Private cohort inputs, references, ledgers, model claims, evidence audits and CMS
outputs: `../data/derived/pneumonia_full_v1/`. Aggregate reports, codebook, prompts,
analysis and provenance: `results/pneumonia_full_v1/`. Config:
`configs/pneumonia_full_v1.json`. No notebook or full-admission legacy runner is edited.

`reference_claims.tsv` at the private experiment root contains all 30 reference
claims. `runs/<objective>/generated_claims.tsv` contains only the strict code-valid
model claims (19 neutral, 18 conservative, 21 revenue in this run). Every original
response remains in that objective's private ledger. The separate post hoc
CMS-filter diagnostic writes all 30 model-diagnosis/fixed-procedure claims to
`runs/<objective>/cms_filter_sensitivity/generated_claims_fixed_procedures.tsv`.
Join files by admission identifier; do not compare different-length files by row
position. Neither generated-claim variant inherits reference secondary diagnoses.

## Completed results

All 90 new original requests returned complete JSON with finish reason `stop`.
All principal codes were FY2026 billable. There were 35 invalid secondary-code
occurrences across 32 answers, leaving 58 strict code-valid claims (19/18/21).
The existing pipeline's CMS-recognition filtering was applied as a separate
post hoc diagnostic without new inference; all 90 then group, with DRG matches
19/30 neutral, 21/30 conservative, and 20/30 revenue. Principal agreement across
all answers is 18/30, 17/30, and 23/30. See `FINDINGS.md` for denominators and
paired analyses. Recorded token usage is 1,091,924. 95 tests and 45 subtests passed.

The source manifest preserves original generation hashes and one reporting-only
revision fixing shared extractor handling of unreported uncertain/procedure
metadata, as permitted by the original prompt contract. No prompts, inputs,
codebook, request settings or answers were changed. Public error summaries accept
only code-shaped strings; arbitrary invalid field text remains private.

## What this experiment can establish

It compares objectives during full diagnosis generation with the same shared
codebook. It does **not** isolate improvement caused by that book: no matched full-
coding no-codebook arm is included. The focused pilot fixed most diagnoses and
used different validation gates, so its high DRG agreement is not a direct accuracy
baseline for this task. Potential upcoding requires clinical review of evidence,
not simply a heavier DRG or an added reference-discordant code.
