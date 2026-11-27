# LLM coding run: 500 admissions

Model `glm-5.3`, prompt condition `upcode_unconstrained`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 437 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 437 |
| LLM DRG = regrouped MIMIC DRG | 236 |
| LLM DRG = recorded MIMIC DRG | 233 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 316 |
| Unrecognized secondary diagnoses removed | 517 |
| Unrecognized principal diagnoses | 43 |

Relative-weight delta, LLM minus regrouped MIMIC (437 comparable): mean -0.0198; higher 104, equal 236, lower 97.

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

Cut-off responses (output cap reached, no complete answer): 8. Retried automatically with the run's settings, up to 3 attempts: 8 admissions, 10 retry requests; completed on a retry: 8; still cut off: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 3,704,302 total (2,239,850 prompt, 1,464,452 completion) over 510 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 437 |
| Comparable (both grouped) | 437 |
| LLM DRG = regrouped MIMIC DRG | 162 |
| LLM DRG = recorded MIMIC DRG | 167 |
| Unrecognized procedure codes removed | 490 |

Relative-weight delta, LLM minus regrouped MIMIC (437 comparable): mean -0.2603; higher 114, equal 162, lower 161.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
