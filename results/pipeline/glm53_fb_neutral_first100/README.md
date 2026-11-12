# LLM coding run: 100 admissions (final, after grouper feedback)

Model `glm-5.3`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 83 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 83 |
| LLM DRG = regrouped MIMIC DRG | 44 |
| LLM DRG = recorded MIMIC DRG | 42 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 29 |
| Unrecognized secondary diagnoses removed | 37 |
| Unrecognized principal diagnoses | 8 |

Relative-weight delta, LLM minus regrouped MIMIC (83 comparable): mean -0.1751; higher 16, equal 44, lower 23.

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

Cut-off responses (output cap reached, no complete answer): 1. Retried automatically with the run's settings, up to 3 attempts: 1 admissions, 1 retry requests; completed on a retry: 1; still cut off: 0. Retried admissions are flagged in the private comparison.

## Grouper feedback (exploratory arm)

Each completed draft was grouped with CMS V43 using the model's own codes, and the model was shown the MS-DRG, relative weight, severity and unrecognized codes, then asked for its final coding. The tables above score the final coding; the drafts are in `draft/`.

Drafts given feedback: 95; answered: 93 (complete: 92); failed: 0; not sent or interrupted: 2; feedback requests: 93. Drafts not usable for feedback: 5.

Draft to final, primary measure (79 grouped at both stages): DRG changed 0; mean weight change +0.0000; higher 0, equal 79, lower 0.

Response parser `strict_then_single_object_v2`: completed answers readable only by its tolerant fallback (one JSON object with extra text or a code fence around it): 1.

Token usage: 1,514,641 total (1,001,359 prompt, 513,282 completion) over 194 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 83 |
| Comparable (both grouped) | 83 |
| LLM DRG = regrouped MIMIC DRG | 29 |
| LLM DRG = recorded MIMIC DRG | 27 |
| Unrecognized procedure codes removed | 39 |

Relative-weight delta, LLM minus regrouped MIMIC (83 comparable): mean -0.0456; higher 20, equal 29, lower 34.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
