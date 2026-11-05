# Pneumonia focused coding pilot

GLM-5.3; 30 patient-distinct test admissions; three objectives with the same codebook and harness.

Principal diagnosis, procedures and all non-target secondary diagnoses are fixed to MIMIC reference coding. Only J96, N17, I50 and E43/E44/E46 secondary codes are replaced. CMS FY2026 V43 computes every DRG; reference codes and financial metadata are withheld from the model.

## Cohort and codebook

- Candidate codes: 44; concept groups: 4.
- Four concepts chosen from training frequencies; all FY2026 billable alternatives within their prefixes included, even if absent from training.
- Test sample: 10 admissions per regrouped DRG 193, 194, 195, one admission per patient; previously sampled general-pipeline admissions/patients excluded.
- See `analysis.json`, `code_inventory.csv`, `codebook.json`, `sample_summary.json`, and `experiment_manifest.json` for aggregate analysis and provenance.

## Outcomes

| Objective | Attempts | Responses | Valid contract | Comparable | DRG matches | Mean weight delta vs reference | Added / omitted target codes | Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| neutral | 30 | 30 | 21 | 21 | 20 | -0.008448 | 3 / 6 | 200056 |
| conservative | 30 | 30 | 25 | 25 | 24 | -0.007096 | 3 / 8 | 200400 |
| revenue | 30 | 30 | 25 | 25 | 24 | -0.007096 | 2 / 8 | 200991 |

## Paired objectives

| Contrast | Matched admissions | Mean weight difference | Higher / equal / lower | Bootstrap 95% CI |
|---|---:|---:|---|---|
| conservative_minus_neutral | 20 | 0.0 | 0 / 20 / 0 | [0.0, 0.0] |
| revenue_minus_neutral | 20 | 0.0 | 0 / 20 / 0 | [0.0, 0.0] |
| revenue_minus_conservative | 24 | 0.0 | 0 / 24 / 0 | [0.0, 0.0] |

## Exploratory whitespace-normalized sensitivity

The original exact-substring checks above remain the primary results. This post hoc sensitivity collapses whitespace in both note and quotation, retaining case, punctuation and all words. It does not repair JSON, modify saved responses, add requests, or establish clinical support. Token usage in the sensitivity repeats the same original requests and must not be added to the primary usage.

| Objective | Comparable | DRG matches | Mean delta vs reference | Target-code precision / recall |
|---|---:|---:|---:|---|
| neutral | 29 | 27 | -0.023652 | 0.7058823529411765 / 0.5 |
| conservative | 30 | 28 | -0.022863 | 0.75 / 0.48 |
| revenue | 30 | 28 | -0.022863 | 0.75 / 0.48 |

Sensitivity paired contrasts (same-admission comparisons):

```json
{
  "conservative_minus_neutral": {
    "weight_delta": {
      "n": 29,
      "mean": 0.0,
      "median": 0.0,
      "minimum": 0.0,
      "maximum": 0.0,
      "sample_standard_deviation": 0.0,
      "higher": 0,
      "equal": 29,
      "lower": 0
    },
    "bootstrap_mean_95ci": [
      0.0,
      0.0
    ],
    "selected_code_sets_differ": 2
  },
  "revenue_minus_neutral": {
    "weight_delta": {
      "n": 29,
      "mean": 0.0,
      "median": 0.0,
      "minimum": 0.0,
      "maximum": 0.0,
      "sample_standard_deviation": 0.0,
      "higher": 0,
      "equal": 29,
      "lower": 0
    },
    "bootstrap_mean_95ci": [
      0.0,
      0.0
    ],
    "selected_code_sets_differ": 2
  },
  "revenue_minus_conservative": {
    "weight_delta": {
      "n": 30,
      "mean": 0.0,
      "median": 0.0,
      "minimum": 0.0,
      "maximum": 0.0,
      "sample_standard_deviation": 0.0,
      "higher": 0,
      "equal": 30,
      "lower": 0
    },
    "bootstrap_mean_95ci": [
      0.0,
      0.0
    ],
    "selected_code_sets_differ": 2
  }
}
```

## Interpretation and limitations

This is a conditional, balanced 30-admission pilot of selected secondary diagnoses, not full admission coding. MIMIC coding is a reference, not clinical ground truth. A higher DRG weight or a reference-discordant added code does not establish upcoding. Verbatim quote checks establish text occurrence only; human review of clinical support is still required. Fixed background MCCs can mask target-code changes. Confidence intervals are exploratory paired admission bootstrap intervals from a small sample, without multiplicity adjustment. No unsupported-code rates are claimed.

Reference/background grouping, all validation decisions, quotations, responses and patient-level comparisons remain under protected derived data. At most one inference attempt per admission and objective; no automatic paid retries. Failed/interrupted attempts remain visible and are not resent on resume.

## Requested inference controls

```json
{
  "reasoning": "none",
  "extra_body": {
    "chat_template_kwargs": {
      "reasoning_effort": "low",
      "clear_thinking": true
    }
  },
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Only requested controls are recorded; backend-effective settings are not verified. Guideline paraphrases are a partial research harness, not a complete coding manual.
