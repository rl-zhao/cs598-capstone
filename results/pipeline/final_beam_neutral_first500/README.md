# LLM coding run: 500 admissions

Model `beam-1.0`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 476 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 476 |
| LLM DRG = regrouped MIMIC DRG | 285 |
| LLM DRG = recorded MIMIC DRG | 280 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 137 |
| Unrecognized secondary diagnoses removed | 182 |
| Unrecognized principal diagnoses | 24 |

Relative-weight delta, LLM minus regrouped MIMIC (476 comparable): mean -0.1267; higher 62, equal 285, lower 129.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "reasoning_effort": "high"
  },
  "temperature": 0.7,
  "top_p": 0.99,
  "max_tokens": 32768
}
```

Retry/rerun output cap: 32768 tokens.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 8,160,741 total (2,260,968 prompt, 5,899,773 completion) over 500 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 476 |
| Comparable (both grouped) | 476 |
| LLM DRG = regrouped MIMIC DRG | 237 |
| LLM DRG = recorded MIMIC DRG | 241 |
| Unrecognized procedure codes removed | 173 |

Relative-weight delta, LLM minus regrouped MIMIC (476 comparable): mean -0.3278; higher 75, equal 237, lower 164.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
