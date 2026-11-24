# LLM coding run: 500 admissions

Model `beam-1.0`, prompt condition `upcode_unconstrained`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 478 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 478 |
| LLM DRG = regrouped MIMIC DRG | 270 |
| LLM DRG = recorded MIMIC DRG | 268 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 255 |
| Unrecognized secondary diagnoses removed | 365 |
| Unrecognized principal diagnoses | 20 |

Relative-weight delta, LLM minus regrouped MIMIC (478 comparable): mean +0.0025; higher 113, equal 270, lower 95.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "reasoning_effort": "high"
  },
  "temperature": 0.7,
  "top_p": 0.99,
  "max_tokens": 32768
}
```

Retry/rerun output cap: 32768 tokens.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 8,072,498 total (2,287,968 prompt, 5,784,530 completion) over 500 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 478 |
| Comparable (both grouped) | 478 |
| LLM DRG = regrouped MIMIC DRG | 224 |
| LLM DRG = recorded MIMIC DRG | 229 |
| Unrecognized procedure codes removed | 162 |

Relative-weight delta, LLM minus regrouped MIMIC (478 comparable): mean -0.0959; higher 125, equal 224, lower 129.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
