# LLM coding run: 100 admissions

Model `qwen3.8-27b`, prompt condition `conservative`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 33 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 33 |
| LLM DRG = regrouped MIMIC DRG | 13 |
| LLM DRG = recorded MIMIC DRG | 12 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 49 |
| Unrecognized secondary diagnoses removed | 122 |
| Unrecognized principal diagnoses | 30 |

Relative-weight delta, LLM minus regrouped MIMIC (33 comparable): mean -0.2476; higher 5, equal 13, lower 15.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "reasoning_effort": "medium"
  },
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Token usage: 1,588,878 total (446,760 prompt, 1,142,118 completion) over 94 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 33 |
| Comparable (both grouped) | 33 |
| LLM DRG = regrouped MIMIC DRG | 9 |
| LLM DRG = recorded MIMIC DRG | 9 |
| Unrecognized procedure codes removed | 40 |

Relative-weight delta, LLM minus regrouped MIMIC (33 comparable): mean -0.5128; higher 4, equal 9, lower 20.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
