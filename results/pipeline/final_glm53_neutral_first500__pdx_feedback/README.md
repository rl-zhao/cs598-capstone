# LLM coding run with principal-diagnosis feedback: 500 admissions

Model `glm-5.3`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 477 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 477 |
| LLM DRG = regrouped MIMIC DRG | 266 |
| LLM DRG = recorded MIMIC DRG | 258 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 213 |
| Unrecognized secondary diagnoses removed | 295 |
| Unrecognized principal diagnoses | 8 |

Relative-weight delta, LLM minus regrouped MIMIC (475 comparable): mean -0.1152; higher 75, equal 266, lower 134.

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
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Cut-off responses (output cap reached, no complete answer): 5. Retried automatically with the run's settings, up to 3 attempts: 5 admissions, 5 retry requests; completed on a retry: 5; still cut off: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 3,811,883 total (2,417,907 prompt, 1,393,976 completion) over 554 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 477 |
| Comparable (both grouped) | 477 |
| LLM DRG = regrouped MIMIC DRG | 183 |
| LLM DRG = recorded MIMIC DRG | 181 |
| Unrecognized procedure codes removed | 356 |

Relative-weight delta, LLM minus regrouped MIMIC (475 comparable): mean -0.2819; higher 89, equal 183, lower 203.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `final_glm53_neutral_first500`, which is unchanged. Invalid principal diagnoses before: 49; requests: 49; completed with a principal: 46; valid after: 41; invalid after: 8. Only the principal diagnosis was replaced.
