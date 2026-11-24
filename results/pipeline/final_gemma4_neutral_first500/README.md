# LLM coding run: 500 admissions

Model `gemma-4-31b-it`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 438 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 438 |
| LLM DRG = regrouped MIMIC DRG | 218 |
| LLM DRG = recorded MIMIC DRG | 209 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 233 |
| Unrecognized secondary diagnoses removed | 349 |
| Unrecognized principal diagnoses | 58 |

Relative-weight delta, LLM minus regrouped MIMIC (437 comparable): mean -0.1740; higher 74, equal 218, lower 145.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "top_k": 64
  },
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 2,656,676 total (2,197,065 prompt, 459,611 completion) over 500 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 438 |
| Comparable (both grouped) | 438 |
| LLM DRG = regrouped MIMIC DRG | 122 |
| LLM DRG = recorded MIMIC DRG | 117 |
| Unrecognized procedure codes removed | 321 |

Relative-weight delta, LLM minus regrouped MIMIC (437 comparable): mean -0.3981; higher 105, equal 122, lower 210.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
