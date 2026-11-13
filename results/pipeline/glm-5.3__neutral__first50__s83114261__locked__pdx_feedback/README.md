# LLM coding run with principal-diagnosis feedback: 50 admissions

Model `glm-5.3`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 47 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 47 |
| LLM DRG = regrouped MIMIC DRG | 23 |
| LLM DRG = recorded MIMIC DRG | 23 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 23 |
| Unrecognized secondary diagnoses removed | 40 |
| Unrecognized principal diagnoses | 1 |

Relative-weight delta, LLM minus regrouped MIMIC (47 comparable): mean -0.1349; higher 9, equal 23, lower 15.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "glm-low",
  "extra_body": {
    "thinking": {
      "type": "enabled"
    },
    "reasoning_effort": "low"
  },
  "temperature": 0,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 8000 tokens.

Cut-off responses (output cap reached, no complete answer): 5. Retried automatically with the run's settings, up to 3 attempts: 5 admissions, 6 retry requests; completed on a retry: 5; still cut off: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 444,989 total (246,012 prompt, 198,977 completion) over 57 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 47 |
| Comparable (both grouped) | 47 |
| LLM DRG = regrouped MIMIC DRG | 14 |
| LLM DRG = recorded MIMIC DRG | 15 |
| Unrecognized procedure codes removed | 36 |

Relative-weight delta, LLM minus regrouped MIMIC (47 comparable): mean -0.1349; higher 12, equal 14, lower 21.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `glm-5.3__neutral__first50__s83114261__locked`, which is unchanged. Invalid principal diagnoses before: 1; requests: 1; completed with a principal: 1; valid after: 0; invalid after: 1. Only the principal diagnosis was replaced.
