# LLM coding run: 50 admissions

Model `glm-5.3`, prompt condition `neutral_v1`.

GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 50 |
| MIMIC reference claims regrouped | 50 |
| Comparable (both grouped) | 50 |
| LLM DRG = regrouped MIMIC DRG | 24 |
| LLM DRG = recorded MIMIC DRG | 23 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 30 |
| Unrecognized secondary diagnoses removed | 35 |
| Unrecognized principal diagnoses | 0 |

Relative-weight delta, LLM minus regrouped MIMIC (50 comparable): mean -0.0932; higher 7, equal 24, lower 19.

Cut-off responses (output cap reached, no complete answer): 5. Retried automatically with the run's settings, up to 3 attempts: 5 admissions, 6 retry requests; completed on a retry: 5; still cut off: 0. Retried admissions are flagged in the private comparison.

Invalid principal diagnoses (not a valid FY 2026 billable code): 2. Re-requested once with prompt `neutral`: 2; completed: 2; valid principal after rerun: 2. Reran admissions are flagged in the private comparison.

Token usage: 446,284 total (259,928 prompt, 186,356 completion) over 58 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 50 |
| Comparable (both grouped) | 50 |
| LLM DRG = regrouped MIMIC DRG | 16 |
| LLM DRG = recorded MIMIC DRG | 16 |
| Unrecognized procedure codes removed | 49 |

Relative-weight delta, LLM minus regrouped MIMIC (50 comparable): mean -0.1130; higher 11, equal 16, lower 23.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
