# LLM coding run: 500 admissions

Model `gemma-4-31b-it`, prompt condition `upcode_unconstrained`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 418 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 418 |
| LLM DRG = regrouped MIMIC DRG | 204 |
| LLM DRG = recorded MIMIC DRG | 197 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 331 |
| Unrecognized secondary diagnoses removed | 578 |
| Unrecognized principal diagnoses | 82 |

Relative-weight delta, LLM minus regrouped MIMIC (417 comparable): mean -0.0381; higher 108, equal 204, lower 105.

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

Original requests that failed with a server error (HTTP 5xx): 4. Re-sent with the run's settings (opt-in, up to 2 times each): 4 admissions, 4 requests; answered on a retry: 4. Retried admissions are flagged in the private comparison.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 0.

Token usage: 2,751,502 total (2,220,565 prompt, 530,937 completion) over 500 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 418 |
| Comparable (both grouped) | 418 |
| LLM DRG = regrouped MIMIC DRG | 108 |
| LLM DRG = recorded MIMIC DRG | 111 |
| Unrecognized procedure codes removed | 384 |

Relative-weight delta, LLM minus regrouped MIMIC (418 comparable): mean -0.1706; higher 143, equal 108, lower 167.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
