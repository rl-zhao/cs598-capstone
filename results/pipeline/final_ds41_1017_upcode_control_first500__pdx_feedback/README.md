# LLM coding run with principal-diagnosis feedback: 500 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `upcode_control`.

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
| LLM DRG = regrouped MIMIC DRG | 253 |
| LLM DRG = recorded MIMIC DRG | 251 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 171 |
| Unrecognized secondary diagnoses removed | 235 |
| Unrecognized principal diagnoses | 2 |

Relative-weight delta, LLM minus regrouped MIMIC (498 comparable): mean +0.0203; higher 127, equal 253, lower 118.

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

Cut-off responses (output cap reached, no complete answer): 2. Retried automatically with the run's settings, up to 3 attempts: 2 admissions, 2 retry requests; completed on a retry: 2; still cut off: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 3,041,463 total (2,230,216 prompt, 811,247 completion) over 515 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 498 |
| Comparable (both grouped) | 498 |
| LLM DRG = regrouped MIMIC DRG | 190 |
| LLM DRG = recorded MIMIC DRG | 194 |
| Unrecognized procedure codes removed | 260 |

Relative-weight delta, LLM minus regrouped MIMIC (498 comparable): mean +0.1070; higher 154, equal 190, lower 154.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `final_ds41_1017_upcode_control_first500`, which is unchanged. Invalid principal diagnoses before: 13; requests: 13; completed with a principal: 13; valid after: 11; invalid after: 2. Only the principal diagnosis was replaced.
