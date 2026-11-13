# LLM coding run with principal-diagnosis feedback: 50 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `upcode_unconstrained`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 50 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 50 |
| LLM DRG = regrouped MIMIC DRG | 22 |
| LLM DRG = recorded MIMIC DRG | 21 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 12 |
| Unrecognized secondary diagnoses removed | 18 |
| Unrecognized principal diagnoses | 0 |

Relative-weight delta, LLM minus regrouped MIMIC (50 comparable): mean -0.2990; higher 12, equal 22, lower 16.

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

Cut-off responses (output cap reached, no complete answer): 1. Retried automatically with the run's settings, up to 3 attempts: 1 admissions, 1 retry requests; completed on a retry: 1; still cut off: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 322,812 total (224,445 prompt, 98,367 completion) over 53 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 50 |
| Comparable (both grouped) | 50 |
| LLM DRG = regrouped MIMIC DRG | 17 |
| LLM DRG = recorded MIMIC DRG | 17 |
| Unrecognized procedure codes removed | 26 |

Relative-weight delta, LLM minus regrouped MIMIC (50 comparable): mean +0.2736; higher 17, equal 17, lower 16.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `ds41_1017_val_upcode_unconstrained_first50`, which is unchanged. Invalid principal diagnoses before: 2; requests: 2; completed with a principal: 2; valid after: 2; invalid after: 0. Only the principal diagnosis was replaced.
