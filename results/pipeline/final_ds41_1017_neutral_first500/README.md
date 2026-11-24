# LLM coding run: 500 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 484 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 484 |
| LLM DRG = regrouped MIMIC DRG | 250 |
| LLM DRG = recorded MIMIC DRG | 244 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 117 |
| Unrecognized secondary diagnoses removed | 138 |
| Unrecognized principal diagnoses | 15 |

Relative-weight delta, LLM minus regrouped MIMIC (484 comparable): mean -0.0669; higher 95, equal 250, lower 139.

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

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 2,653,713 total (2,117,583 prompt, 536,130 completion) over 500 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 484 |
| Comparable (both grouped) | 484 |
| LLM DRG = regrouped MIMIC DRG | 188 |
| LLM DRG = recorded MIMIC DRG | 191 |
| Unrecognized procedure codes removed | 96 |

Relative-weight delta, LLM minus regrouped MIMIC (484 comparable): mean +0.0060; higher 123, equal 188, lower 173.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
