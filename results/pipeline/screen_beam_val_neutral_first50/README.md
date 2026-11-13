# LLM coding run: 50 admissions

Model `beam-1.0`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 49 |
| LLM claims grouped | 46 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 46 |
| LLM DRG = regrouped MIMIC DRG | 29 |
| LLM DRG = recorded MIMIC DRG | 27 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 9 |
| Unrecognized secondary diagnoses removed | 13 |
| Unrecognized principal diagnoses | 3 |

Relative-weight delta, LLM minus regrouped MIMIC (46 comparable): mean -0.1889; higher 6, equal 29, lower 11.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "reasoning_effort": "max"
  },
  "temperature": 0.7,
  "top_p": 0.99,
  "max_tokens": 32768
}
```

Retry/rerun output cap: 32768 tokens.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 1,029,578 total (218,084 prompt, 811,494 completion) over 49 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 46 |
| Comparable (both grouped) | 46 |
| LLM DRG = regrouped MIMIC DRG | 24 |
| LLM DRG = recorded MIMIC DRG | 22 |
| Unrecognized procedure codes removed | 16 |

Relative-weight delta, LLM minus regrouped MIMIC (46 comparable): mean -0.3196; higher 7, equal 24, lower 15.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
