# LLM coding run: 100 admissions

Model `glm-5.3`, prompt condition `conservative`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 90 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 90 |
| LLM DRG = regrouped MIMIC DRG | 49 |
| LLM DRG = recorded MIMIC DRG | 46 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 40 |
| Unrecognized secondary diagnoses removed | 55 |
| Unrecognized principal diagnoses | 8 |

Relative-weight delta, LLM minus regrouped MIMIC (90 comparable): mean -0.1322; higher 18, equal 49, lower 23.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "chat_template_kwargs": {
      "reasoning_effort": "low",
      "clear_thinking": true
    }
  },
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 20000
}
```

Retry/rerun output cap: 20000 tokens.

Cut-off responses (output cap reached, no complete answer): 2. Retried automatically with the run's settings, up to 3 attempts: 2 admissions, 2 retry requests; completed on a retry: 2; still cut off: 0. Retried admissions are flagged in the private comparison.

Token usage: 744,919 total (463,925 prompt, 280,994 completion) over 101 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 90 |
| Comparable (both grouped) | 90 |
| LLM DRG = regrouped MIMIC DRG | 32 |
| LLM DRG = recorded MIMIC DRG | 31 |
| Unrecognized procedure codes removed | 61 |

Relative-weight delta, LLM minus regrouped MIMIC (90 comparable): mean -0.5140; higher 19, equal 32, lower 39.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
