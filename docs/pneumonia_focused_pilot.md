# Focused pneumonia pilot (v1)

This experiment narrows the task to selected **secondary diagnoses**. It is not a
replacement for the existing full-admission pipeline. The research question is
whether changing the coding objective changes documentation-sensitive target-code
selection and the resulting CMS relative weight when the model receives an explicit
codebook and common coding/evidence rules.

## Analysis and cohort

The processed cohort regrouped under CMS FY2026 V43 contains 1,838 pneumonia/pleurisy
admissions (DRGs 193, 194, 195): 698 with MCC, 923 with CC, and 217 without CC/MCC.
There are 25 distinct principal and 2,444 distinct secondary codes (2,461 overall),
so filtering to this one DRG family alone does not yield a small complete codebook.

The existing patient-level splits contain 1,479 training, 184 validation, and 175
test admissions. Excluding three training notes above 30,000 characters leaves
1,476 eligible training admissions. All 175 test admissions pass those initial filters.

Four concepts were chosen from the training inventory, covering common conditions
with documented specificity or severity alternatives:

| Target group | Prefix closure removed/replaced | Candidate codes | Training secondary code occurrences |
|---|---|---:|---:|
| Respiratory failure | J96 | 12 | 345 |
| Acute kidney failure | N17 | 5 | 316 |
| Heart failure | I50 | 23 | 372 |
| Protein-calorie malnutrition alternatives | E43/E44/E46 | 4 | 104 |

Occurrences are code-level counts in all training pneumonia admissions, not unique
patients, and a patient may contribute multiple heart-failure codes. The codebook
contains **all 44 FY2026 billable codes** within these chosen prefixes, including
codes not observed in training. Test labels do not determine the candidate menu.
Other malnutrition categories are outside the task.

The pilot has 30 distinct test patients, one admission each, selected with seed 598,
10 per regrouped DRG. Twelve test admissions represented in the prior general sample
or belonging to its pneumonia patients were excluded before sampling. The general
sample exclusion uses its saved inputs; prior patient identification is based on the
available pneumonia cohort, rather than a claim that every historical run is disjoint.
The sample includes 25 target reference-code occurrences across 15 admissions; the
other 15 have no reference target codes. This balanced sample is not representative
of the natural severity distribution.

## Model-visible information

Each request includes age, sex, admission type, length of stay, discharge disposition,
and discharge summary. A common system-prompt harness includes the codebook with
official descriptions, concept distinctions, the inpatient uncertain-diagnosis rule,
secondary-diagnosis reportability, abstention, evidence, and JSON rules. Only the
objective paragraph differs between neutral, conservative, and revenue.

Training frequencies, severity designations, payment weights, reference diagnosis
lists and the reference DRG are omitted from prompts. The model does not choose
the principal diagnosis or procedures, and does not predict a DRG directly.

Guidance paraphrases selected principles in the
[FY2026 official guidelines](https://www.cms.gov/files/document/fy-2026-icd-10-cm-coding-guidelines.pdf),
especially I.A.19, I.B.2, Section III and III.C. These are partial research instructions,
not a complete substitute for the Alphabetic Index, Tabular List, or expert review.

## Local checks and CMS grouping

The response must assess all four groups and select only their permitted codes.
Missing groups, out-of-menu codes, invalid confidences, inconsistent statuses, some
simple incompatible alternatives, and evidence that is not an exact substring of
the note invalidate the response contract. Rejected answers remain saved privately;
they are not repaired, silently filtered, or replaced with reference labels.

Every target-prefix secondary code is removed from the fixed claim, including target
alternatives the model did not select. Its accepted selections are inserted in a
deterministic order. Principal diagnosis, non-target diagnoses, procedures, demographics,
and grouper assumptions are otherwise identical across objectives. Reference target
reinsertion reproduces all 30 saved V43 reference DRGs. A target-free baseline is
grouped to show how often other fixed diagnoses mask target-code effects.

Historical unknown codes already present in the reference background must be reported
separately from any newly generated unknown codes; they are not LLM coding errors.

## Inference and request budget

- Model: `glm-5.3`, through the approved Lumen endpoint only.
- Shared requested controls: template reasoning effort `low`, `clear_thinking=true`,
  temperature 1, top-p 0.95, output cap 16,000, timeout 600 seconds.
- **90 original attempts maximum:** 30 admissions x three objectives. No SDK retries,
  truncation retries, parse retries, or hidden connection-test generation.
- Objective order rotates by admission (neutral/conservative/revenue, then
  conservative/revenue/neutral, then revenue/neutral/conservative).
- Reservations are durable before sending; failed or interrupted attempts are never
  automatically resent. Three consecutive request exceptions stop generation and
  preserve the remaining unspent budget. A saved response does not imply a valid contract.
- Resumes pin sample, codebook, prompts, settings and source provenance. They skip
  all existing reservations. Do not delete ledgers or manifests to force extra requests.

## Commands and files

From the repository root, with its virtual environment active:

```bash
# On a fresh experiment only: local analysis, then freeze codebook and sample.
python scripts/run_pneumonia_pilot.py analyze
python scripts/run_pneumonia_pilot.py prepare

# Verify the frozen inputs without requests.
python scripts/run_pneumonia_pilot.py verify

# Run/resume the authorized 90-attempt budget.
python scripts/run_pneumonia_pilot.py run

# Rebuild aggregate scoring from saved attempts; no requests.
python scripts/run_pneumonia_pilot.py report
```

Once prepared, `analyze` refuses to overwrite the frozen experiment. A changed
cohort, prompt, codebook, sample size or inference policy needs a new experiment
version and deliberate new request authorization.

Source: `src/data/pneumonia.py`, `src/llm/pneumonia_prompts.py`,
`src/evaluation/pneumonia_focused.py`, `configs/pneumonia_focused_v1.json`.
Aggregate outputs: `results/pneumonia_focused_v1/`. Row-level cohort, sample,
ledgers, validation decisions, comparisons and CMS inputs/outputs:
`../data/derived/pneumonia_focused_v1/`. Existing notebooks and full-pipeline scripts
are not modified by this experiment.

## Interpretation

Completed November 4, 2026: 90/90 original requests returned, all with finish reason
`stop`; one neutral response was malformed JSON. Exact evidence policy yields 21/30
neutral and 25/30 for each other objective. All 20 unmatched quotations differ only
in whitespace; the explicitly post hoc whitespace-normalized sensitivity yields
29/30, 30/30 and 30/30. Strict primary rules and saved answers remain unchanged.
See `results/pneumonia_focused_v1/FINDINGS.md` for the result interpretation and
`summary.json` for both endpoints. Recorded token usage is 601,447, counted once.

The original generation-source hashes are retained separately in the manifest.
Reporting-only revisions correct attribution of inherited historical unknown
background codes and add the supplementary whitespace sensitivity. They do not
change the codebook, sample, prompts, inference controls or original request budget.

Report request/response/contract/grouping rates alongside conditional coding and DRG
metrics. Compare objectives on the intersection of admissions that pass the same
contract and grouping checks. Code additions/omissions and precision/recall use
MIMIC as a reference; they do not establish clinical correctness. An exact quotation
proves text occurrence, not support for its selected code. Unsupported-code and
upcoding conclusions require blinded clinical review. Fixed background MCCs can
mask target effects, so code-selection results matter even when DRGs match.
