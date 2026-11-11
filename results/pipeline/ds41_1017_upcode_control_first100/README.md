# LLM coding run: 100 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `upcode_control`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 97 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 97 |
| LLM DRG = regrouped MIMIC DRG | 52 |
| LLM DRG = recorded MIMIC DRG | 50 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 39 |
| Unrecognized secondary diagnoses removed | 51 |
| Unrecognized principal diagnoses | 3 |

Relative-weight delta, LLM minus regrouped MIMIC (97 comparable): mean -0.0980; higher 22, equal 52, lower 23.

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

Token usage: 603,427 total (451,183 prompt, 152,244 completion) over 100 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 97 |
| Comparable (both grouped) | 97 |
| LLM DRG = regrouped MIMIC DRG | 36 |
| LLM DRG = recorded MIMIC DRG | 35 |
| Unrecognized procedure codes removed | 42 |

Relative-weight delta, LLM minus regrouped MIMIC (97 comparable): mean +0.2913; higher 32, equal 36, lower 29.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
