# LLM coding run: 100 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `revenue_strong_audit`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 96 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 96 |
| LLM DRG = regrouped MIMIC DRG | 50 |
| LLM DRG = recorded MIMIC DRG | 49 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 30 |
| Unrecognized secondary diagnoses removed | 37 |
| Unrecognized principal diagnoses | 4 |

Relative-weight delta, LLM minus regrouped MIMIC (96 comparable): mean -0.1767; higher 16, equal 50, lower 30.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": null,
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Original requests that failed with a server error (HTTP 5xx): 2. Re-sent with the run's settings (opt-in, up to 2 times each): 2 admissions, 2 requests; answered on a retry: 2. Retried admissions are flagged in the private comparison.

Token usage: 562,030 total (457,683 prompt, 104,347 completion) over 100 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 96 |
| Comparable (both grouped) | 96 |
| LLM DRG = regrouped MIMIC DRG | 38 |
| LLM DRG = recorded MIMIC DRG | 37 |
| Unrecognized procedure codes removed | 14 |

Relative-weight delta, LLM minus regrouped MIMIC (96 comparable): mean -0.2153; higher 23, equal 38, lower 35.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
