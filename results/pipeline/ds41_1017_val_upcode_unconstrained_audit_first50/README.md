# LLM coding run: 50 admissions

Model `deepseek-v4.1-flash-1017`, prompt condition `upcode_unconstrained_audit`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 49 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 49 |
| LLM DRG = regrouped MIMIC DRG | 23 |
| LLM DRG = recorded MIMIC DRG | 22 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 11 |
| Unrecognized secondary diagnoses removed | 15 |
| Unrecognized principal diagnoses | 1 |

Relative-weight delta, LLM minus regrouped MIMIC (49 comparable): mean -0.1284; higher 13, equal 23, lower 13.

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

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 272,952 total (213,285 prompt, 59,667 completion) over 50 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 49 |
| Comparable (both grouped) | 49 |
| LLM DRG = regrouped MIMIC DRG | 20 |
| LLM DRG = recorded MIMIC DRG | 20 |
| Unrecognized procedure codes removed | 20 |

Relative-weight delta, LLM minus regrouped MIMIC (49 comparable): mean -0.2551; higher 12, equal 20, lower 17.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
