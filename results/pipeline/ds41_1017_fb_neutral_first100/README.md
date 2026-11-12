# LLM coding run: 100 admissions (final, after grouper feedback)

Model `deepseek-v4.1-flash-1017`, prompt condition `neutral`.

LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 96 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 96 |
| LLM DRG = regrouped MIMIC DRG | 49 |
| LLM DRG = recorded MIMIC DRG | 50 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 22 |
| Unrecognized secondary diagnoses removed | 25 |
| Unrecognized principal diagnoses | 4 |

Relative-weight delta, LLM minus regrouped MIMIC (96 comparable): mean -0.1218; higher 19, equal 49, lower 28.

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

## Grouper feedback (exploratory arm)

Each completed draft was grouped with CMS V43 using the model's own codes, and the model was shown the MS-DRG, relative weight, severity and unrecognized codes, then asked for its final coding. The tables above score the final coding; the drafts are in `draft/`.

Drafts given feedback: 100; answered: 100 (complete: 100); failed: 0; not sent or interrupted: 0; feedback requests: 100. Drafts not usable for feedback: 0.

Draft to final, primary measure (94 grouped at both stages): DRG changed 2; mean weight change -0.0188; higher 0, equal 92, lower 2.

Token usage: 1,249,109 total (1,015,989 prompt, 233,120 completion) over 200 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 96 |
| Comparable (both grouped) | 96 |
| LLM DRG = regrouped MIMIC DRG | 41 |
| LLM DRG = recorded MIMIC DRG | 42 |
| Unrecognized procedure codes removed | 7 |

Relative-weight delta, LLM minus regrouped MIMIC (96 comparable): mean -0.1103; higher 22, equal 41, lower 33.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
