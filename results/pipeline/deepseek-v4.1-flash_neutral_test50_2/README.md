# LLM coding run: 50 admissions

Model `deepseek-v4.1-flash`, prompt condition `neutral_v1`.

GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 47 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 47 |
| LLM DRG = regrouped MIMIC DRG | 23 |
| LLM DRG = recorded MIMIC DRG | 22 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 17 |
| Unrecognized secondary diagnoses removed | 23 |
| Unrecognized principal diagnoses | 2 |

Relative-weight delta, LLM minus regrouped MIMIC (47 comparable): mean -0.0304; higher 12, equal 23, lower 12.

Cut-off responses (output cap reached, no complete answer): 8. Retried automatically with the run's settings, up to 3 attempts: 8 admissions, 10 retry requests; completed on a retry: 7; still cut off: 1. Retried admissions are flagged in the private comparison.

Token usage: 417,804 total (253,661 prompt, 164,143 completion) over 60 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 47 |
| Comparable (both grouped) | 47 |
| LLM DRG = regrouped MIMIC DRG | 16 |
| LLM DRG = recorded MIMIC DRG | 14 |
| Unrecognized procedure codes removed | 19 |

Relative-weight delta, LLM minus regrouped MIMIC (47 comparable): mean +0.0446; higher 14, equal 16, lower 17.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
