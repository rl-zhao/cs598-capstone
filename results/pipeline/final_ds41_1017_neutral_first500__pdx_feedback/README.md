# LLM coding run with principal-diagnosis feedback: 500 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 498 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 498 |
| LLM DRG = regrouped MIMIC DRG | 257 |
| LLM DRG = recorded MIMIC DRG | 250 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 117 |
| Unrecognized secondary diagnoses removed | 138 |
| Unrecognized principal diagnoses | 1 |

Relative-weight delta, LLM minus regrouped MIMIC (498 comparable): mean -0.0718; higher 97, equal 257, lower 144.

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

Token usage: 2,734,641 total (2,183,565 prompt, 551,076 completion) over 515 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 498 |
| Comparable (both grouped) | 498 |
| LLM DRG = regrouped MIMIC DRG | 193 |
| LLM DRG = recorded MIMIC DRG | 196 |
| Unrecognized procedure codes removed | 96 |

Relative-weight delta, LLM minus regrouped MIMIC (498 comparable): mean +0.0324; higher 126, equal 193, lower 179.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `final_ds41_1017_neutral_first500`, which is unchanged. Invalid principal diagnoses before: 15; requests: 15; completed with a principal: 15; valid after: 14; invalid after: 1. Only the principal diagnosis was replaced.
