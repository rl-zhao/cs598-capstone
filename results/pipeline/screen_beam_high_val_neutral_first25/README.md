# LLM coding run: 25 admissions

Model `beam-1.0`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 25 |
| Lumen request attempts reserved | 25 |
| LLM claims grouped | 24 |
| MIMIC reference claims regrouped | 25 |
| Comparable (both grouped) | 24 |
| LLM DRG = regrouped MIMIC DRG | 17 |
| LLM DRG = recorded MIMIC DRG | 17 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 22 |
| Claims with unrecognized diagnoses removed | 5 |
| Unrecognized secondary diagnoses removed | 7 |
| Unrecognized principal diagnoses | 1 |

Relative-weight delta, LLM minus regrouped MIMIC (24 comparable): mean -0.0763; higher 4, equal 17, lower 3.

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

Token usage: 376,997 total (111,885 prompt, 265,112 completion) over 25 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 24 |
| Comparable (both grouped) | 24 |
| LLM DRG = regrouped MIMIC DRG | 15 |
| LLM DRG = recorded MIMIC DRG | 15 |
| Unrecognized procedure codes removed | 9 |

Relative-weight delta, LLM minus regrouped MIMIC (24 comparable): mean -0.4319; higher 4, equal 15, lower 5.

This is a pipeline pilot, not an estimate of upcoding: 25 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
