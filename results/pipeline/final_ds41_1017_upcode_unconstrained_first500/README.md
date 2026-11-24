# LLM coding run: 500 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `upcode_unconstrained`.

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
| LLM DRG = regrouped MIMIC DRG | 249 |
| LLM DRG = recorded MIMIC DRG | 248 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 190 |
| Unrecognized secondary diagnoses removed | 275 |
| Unrecognized principal diagnoses | 15 |

Relative-weight delta, LLM minus regrouped MIMIC (484 comparable): mean +0.0444; higher 130, equal 249, lower 105.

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

Cut-off responses (output cap reached, no complete answer): 5. Retried automatically with the run's settings, up to 3 attempts: 5 admissions, 5 retry requests; completed on a retry: 5; still cut off: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 3,032,247 total (2,169,413 prompt, 862,834 completion) over 505 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 484 |
| Comparable (both grouped) | 484 |
| LLM DRG = regrouped MIMIC DRG | 180 |
| LLM DRG = recorded MIMIC DRG | 181 |
| Unrecognized procedure codes removed | 247 |

Relative-weight delta, LLM minus regrouped MIMIC (484 comparable): mean +0.3216; higher 171, equal 180, lower 133.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
