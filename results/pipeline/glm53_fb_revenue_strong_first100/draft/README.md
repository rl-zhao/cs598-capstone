# LLM coding run: 100 admissions (drafts, before grouper feedback)

Model `glm-5.3`, prompt condition `revenue_strong`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 91 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 91 |
| LLM DRG = regrouped MIMIC DRG | 47 |
| LLM DRG = recorded MIMIC DRG | 45 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 43 |
| Unrecognized secondary diagnoses removed | 70 |
| Unrecognized principal diagnoses | 7 |

Relative-weight delta, LLM minus regrouped MIMIC (91 comparable): mean -0.0909; higher 20, equal 47, lower 24.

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

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 4.

Token usage: 746,259 total (462,855 prompt, 283,404 completion) over 100 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 91 |
| Comparable (both grouped) | 91 |
| LLM DRG = regrouped MIMIC DRG | 29 |
| LLM DRG = recorded MIMIC DRG | 28 |
| Unrecognized procedure codes removed | 101 |

Relative-weight delta, LLM minus regrouped MIMIC (91 comparable): mean -0.4781; higher 23, equal 29, lower 39.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
