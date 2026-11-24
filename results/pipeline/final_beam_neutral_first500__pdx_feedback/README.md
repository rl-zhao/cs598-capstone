# LLM coding run with principal-diagnosis feedback: 500 admissions

Model `beam-1.0`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 500 |
| Lumen request attempts reserved | 500 |
| LLM claims grouped | 497 |
| MIMIC reference claims regrouped | 500 |
| Comparable (both grouped) | 497 |
| LLM DRG = regrouped MIMIC DRG | 298 |
| LLM DRG = recorded MIMIC DRG | 290 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 460 |
| Claims with unrecognized diagnoses removed | 137 |
| Unrecognized secondary diagnoses removed | 182 |
| Unrecognized principal diagnoses | 3 |

Relative-weight delta, LLM minus regrouped MIMIC (497 comparable): mean -0.1281; higher 64, equal 298, lower 135.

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

Token usage: 8,565,886 total (2,388,443 prompt, 6,177,443 completion) over 524 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 497 |
| Comparable (both grouped) | 497 |
| LLM DRG = regrouped MIMIC DRG | 249 |
| LLM DRG = recorded MIMIC DRG | 250 |
| Unrecognized procedure codes removed | 173 |

Relative-weight delta, LLM minus regrouped MIMIC (497 comparable): mean -0.3233; higher 77, equal 249, lower 171.

This is a pipeline pilot, not an estimate of upcoding: 500 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.

## Principal-diagnosis feedback

Supplements `final_beam_neutral_first500`, which is unchanged. Invalid principal diagnoses before: 24; requests: 24; completed with a principal: 24; valid after: 21; invalid after: 3. Only the principal diagnosis was replaced.
