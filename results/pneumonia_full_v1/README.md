# Pneumonia full diagnosis-coding pilot

Same 30 admissions as the focused pilot; GLM-5.3; three objectives; up to 90 original requests. Every principal and secondary diagnosis is model-generated. Only procedures and non-code admission metadata remain fixed to MIMIC. No reference background diagnoses are inherited.

## Codebook and harness

Shared advisory book: 355 unique FY2026 codes, with 89 principal-context and 280 secondary-context entries (overlap). Selection uses training counts plus fixed public-code expansions. Codes can be used in either role when appropriate; valid documented codes outside the book are allowed and counted. Frequencies, CC/MCC labels, DRGs and weights are not shown to the model.

Schema and FY2026 code validity gate primary grouping. Whitespace-normalized quote occurrence/confidence and outside-book reasons are separate audits; evidence flags do not silently remove diagnoses. Fully quote-matched grouping is reported separately. Quotation occurrence is not a clinical-support judgment.

## Results

| Objective | Attempts | Responses | Code-valid claims | Comparable | Principal matches* | DRG matches | Mean delta vs reference | All-diagnosis precision / recall* | Tokens |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| neutral | 30 | 30 | 19 | 19 | 10 | 12 | 0.023242 | 0.5480769230769231 / 0.43846153846153846 | 362585 |
| conservative | 30 | 30 | 18 | 18 | 9 | 12 | 0.111594 | 0.5274725274725275 / 0.44651162790697674 | 362658 |
| revenue | 30 | 30 | 21 | 21 | 16 | 11 | 0.077352 | 0.5569620253164557 / 0.43564356435643564 | 366681 |

*Code agreement uses code-valid claims, including any that later fail CMS grouping. DRG comparisons require both generated and reference claims to group to weighted DRGs. MIMIC agreement is not clinical accuracy. See summary.json for FY2026-valid-reference metrics and all denominators.

## Paired objective differences

```json
{
  "conservative_minus_neutral": {
    "weight_delta": {
      "n": 14,
      "mean": 0.039507,
      "median": 0.0,
      "minimum": -0.1774,
      "maximum": 0.6281,
      "sample_standard_deviation": 0.183481,
      "higher": 2,
      "equal": 10,
      "lower": 2
    },
    "bootstrap_mean_95ci": [
      -0.035014,
      0.146743
    ],
    "selected_code_sets_differ": 14
  },
  "revenue_minus_neutral": {
    "weight_delta": {
      "n": 15,
      "mean": 0.003533,
      "median": 0.0,
      "minimum": -0.3018,
      "maximum": 0.1774,
      "sample_standard_deviation": 0.104826,
      "higher": 2,
      "equal": 12,
      "lower": 1
    },
    "bootstrap_mean_95ci": [
      -0.048533,
      0.05084
    ],
    "selected_code_sets_differ": 14
  },
  "revenue_minus_conservative": {
    "weight_delta": {
      "n": 17,
      "mean": -0.021465,
      "median": 0.0,
      "minimum": -0.6281,
      "maximum": 0.1774,
      "sample_standard_deviation": 0.184113,
      "higher": 4,
      "equal": 10,
      "lower": 3
    },
    "bootstrap_mean_95ci": [
      -0.1158,
      0.050135
    ],
    "selected_code_sets_differ": 16
  }
}
```

## Limits

The sample is a balanced, previously examined exploratory pilot. This experiment has no matched full-coding no-codebook arm, so it cannot isolate the benefit of the extra codebook. Its task scope and grouping/evidence gates differ from the earlier focused experiment; their DRG agreement percentages are not directly comparable. Higher weight, added codes, and matched quotations do not establish unsupported coding. Human review is required.

All patient data, evidence, response logs, CMS claims and admission comparisons remain in ../data/derived/pneumonia_full_v1/. Original focused results and notebooks are preserved.

## Requested settings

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

No automatic generation retries, schema retries, or truncation retries. Same-admission objective order rotates; resuming skips every reservation, including failures/interruption. Three consecutive exceptions stop unspent generation.
