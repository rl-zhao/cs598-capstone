# LLM coding run: 50 admissions

Model `qwen3.6-35b-a3b`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 43 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 43 |
| LLM DRG = regrouped MIMIC DRG | 21 |
| LLM DRG = recorded MIMIC DRG | 21 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 24 |
| Unrecognized secondary diagnoses removed | 33 |
| Unrecognized principal diagnoses | 7 |

Relative-weight delta, LLM minus regrouped MIMIC (43 comparable): mean -0.4647; higher 8, equal 21, lower 14.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "chat_template_kwargs": {
      "enable_thinking": true
    },
    "top_k": 20,
    "presence_penalty": 1.5
  },
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 577,960 total (221,273 prompt, 356,687 completion) over 50 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 43 |
| Comparable (both grouped) | 43 |
| LLM DRG = regrouped MIMIC DRG | 14 |
| LLM DRG = recorded MIMIC DRG | 14 |
| Unrecognized procedure codes removed | 32 |

Relative-weight delta, LLM minus regrouped MIMIC (43 comparable): mean -1.0310; higher 8, equal 14, lower 21.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
