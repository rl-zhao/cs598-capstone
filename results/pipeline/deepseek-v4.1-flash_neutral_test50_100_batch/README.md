# LLM coding run: 100 admissions

Model `deepseek-v4.1-flash`, prompt condition `neutral_v1`.

GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 100 |
| Lumen request attempts reserved | 100 |
| LLM claims grouped | 94 |
| MIMIC reference claims regrouped | 100 |
| Comparable (both grouped) | 94 |
| LLM DRG = regrouped MIMIC DRG | 53 |
| LLM DRG = recorded MIMIC DRG | 52 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 92 |
| Claims with unrecognized diagnoses removed | 36 |
| Unrecognized secondary diagnoses removed | 48 |
| Unrecognized principal diagnoses | 4 |

Relative-weight delta, LLM minus regrouped MIMIC (94 comparable): mean -0.1252; higher 18, equal 53, lower 23.

Cut-off responses (output cap reached, no complete answer): 11. Retried automatically with the run's settings, up to 3 attempts: 11 admissions, 13 retry requests; completed on a retry: 10; still cut off: 1. Retried admissions are flagged in the private comparison.

Token usage: 732,548 total (481,473 prompt, 251,075 completion) over 111 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 94 |
| Comparable (both grouped) | 94 |
| LLM DRG = regrouped MIMIC DRG | 37 |
| LLM DRG = recorded MIMIC DRG | 36 |
| Unrecognized procedure codes removed | 23 |

Relative-weight delta, LLM minus regrouped MIMIC (94 comparable): mean -0.0979; higher 24, equal 37, lower 33.

This is a pipeline pilot, not an estimate of upcoding: 100 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
