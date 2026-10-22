# LLM coding run: 50 admissions

Model `glm-5.3`, prompt condition `neutral`.

GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 50 |
| Lumen request attempts reserved | 50 |
| LLM claims grouped | 42 |
| MIMIC reference claims regrouped | 47 |
| Comparable (both grouped) | 39 |
| LLM DRG = regrouped MIMIC DRG | 22 |
| LLM DRG = recorded MIMIC DRG | 25 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 45 |
| Claims with unrecognized diagnoses removed | 21 |
| Unrecognized secondary diagnoses removed | 33 |
| Unrecognized principal diagnoses | 2 |

Relative-weight delta, LLM minus regrouped MIMIC (39 comparable): mean -0.0215; higher 7, equal 22, lower 10.

Token usage: 341,488 total (216,973 prompt, 124,515 completion) over 50 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 42 |
| Comparable (both grouped) | 39 |
| LLM DRG = regrouped MIMIC DRG | 14 |
| LLM DRG = recorded MIMIC DRG | 18 |
| Unrecognized procedure codes removed | 40 |

Relative-weight delta, LLM minus regrouped MIMIC (39 comparable): mean -0.3181; higher 10, equal 14, lower 15.

This is a pipeline pilot, not an estimate of upcoding: 50 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
