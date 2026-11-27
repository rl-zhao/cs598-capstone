# LLM coding run with principal-diagnosis feedback: 500 admissions

Model `gemma-4-31b-it`, prompt condition `upcode_control`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 488 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 488 |
| LLM DRG = regrouped MIMIC DRG | 237 |
| LLM DRG = recorded MIMIC DRG | 230 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 301 |
| Unrecognized secondary diagnoses removed | 535 |
| Unrecognized principal diagnoses | 12 |

Relative-weight delta, LLM minus regrouped MIMIC (488 comparable): mean -0.0527; higher 119, equal 237, lower 132.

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

Token usage: 3,163,383 total (2,570,993 prompt, 592,390 completion) over 571 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 488 |
| Comparable (both grouped) | 488 |
| LLM DRG = regrouped MIMIC DRG | 132 |
| LLM DRG = recorded MIMIC DRG | 135 |
| Unrecognized procedure codes removed | 363 |

Relative-weight delta, LLM minus regrouped MIMIC (488 comparable): mean -0.2828; higher 162, equal 132, lower 194.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `final_gemma4_upcode_control_first500`, which is unchanged. Invalid principal diagnoses before: 71; requests: 71; completed with a principal: 71; valid after: 59; invalid after: 12. Only the principal diagnosis was replaced.
