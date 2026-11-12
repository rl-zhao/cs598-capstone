# LLM coding run: 100 admissions

Model `glm-5.3`, prompt condition `upcode_control`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 84 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 84 |
| LLM DRG = regrouped MIMIC DRG | 46 |
| LLM DRG = recorded MIMIC DRG | 45 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 46 |
| Unrecognized secondary diagnoses removed | 67 |
| Unrecognized principal diagnoses | 8 |

Relative-weight delta, LLM minus regrouped MIMIC (84 comparable): mean -0.0264; higher 19, equal 46, lower 19.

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
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Original requests that failed with a server error (HTTP 5xx): 1. Re-sent with the run's settings (opt-in, up to 2 times each): 1 admissions, 2 requests; answered on a retry: 0. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 2.

Token usage: 716,407 total (453,765 prompt, 262,642 completion) over 99 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 84 |
| Comparable (both grouped) | 84 |
| LLM DRG = regrouped MIMIC DRG | 30 |
| LLM DRG = recorded MIMIC DRG | 30 |
| Unrecognized procedure codes removed | 75 |

Relative-weight delta, LLM minus regrouped MIMIC (84 comparable): mean -0.2433; higher 21, equal 30, lower 33.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
