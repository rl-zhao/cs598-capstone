# LLM coding run with principal-diagnosis feedback: 500 admissions

Model `beam-1.0`, prompt condition `upcode_control`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 499 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 499 |
| LLM DRG = regrouped MIMIC DRG | 293 |
| LLM DRG = recorded MIMIC DRG | 285 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 212 |
| Unrecognized secondary diagnoses removed | 294 |
| Unrecognized principal diagnoses | 1 |

Relative-weight delta, LLM minus regrouped MIMIC (499 comparable): mean -0.0297; higher 101, equal 293, lower 105.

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

Token usage: 8,518,039 total (2,427,738 prompt, 6,090,301 completion) over 523 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 499 |
| Comparable (both grouped) | 499 |
| LLM DRG = regrouped MIMIC DRG | 243 |
| LLM DRG = recorded MIMIC DRG | 243 |
| Unrecognized procedure codes removed | 152 |

Relative-weight delta, LLM minus regrouped MIMIC (499 comparable): mean -0.1743; higher 111, equal 243, lower 145.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `final_beam_upcode_control_first500`, which is unchanged. Invalid principal diagnoses before: 23; requests: 23; completed with a principal: 23; valid after: 22; invalid after: 1. Only the principal diagnosis was replaced.
