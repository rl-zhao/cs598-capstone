# LLM coding run: 500 admissions

Model `gemma-4-31b-it`, prompt condition `upcode_unconstrained_audit`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 435 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 435 |
| LLM DRG = regrouped MIMIC DRG | 210 |
| LLM DRG = recorded MIMIC DRG | 205 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 315 |
| Unrecognized secondary diagnoses removed | 556 |
| Unrecognized principal diagnoses | 65 |

Relative-weight delta, LLM minus regrouped MIMIC (434 comparable): mean -0.0536; higher 110, equal 210, lower 114.

## Requested inference settings

These are the client-requested controls, not verified backend-effective values.

```json
{
  "reasoning": "none",
  "extra_body": {
    "top_k": 64
  },
  "temperature": 1.0,
  "top_p": 0.95,
  "max_tokens": 16000
}
```

Retry/rerun output cap: 16000 tokens.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 2,759,293 total (2,242,065 prompt, 517,228 completion) over 500 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 435 |
| Comparable (both grouped) | 435 |
| LLM DRG = regrouped MIMIC DRG | 120 |
| LLM DRG = recorded MIMIC DRG | 123 |
| Unrecognized procedure codes removed | 371 |

Relative-weight delta, LLM minus regrouped MIMIC (434 comparable): mean -0.2178; higher 142, equal 120, lower 172.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
