# Five-admission GLM base-prompt pilot

Model `glm-5.3`, prompt condition `existing_base_prompt`.

GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 5 |
| Lumen request attempts reserved | 5 |
| LLM claims grouped | 5 |
| MIMIC reference claims regrouped | 5 |
| Comparable (both grouped) | 5 |
| LLM DRG = regrouped MIMIC DRG | 3 |
| LLM DRG = recorded MIMIC DRG | 3 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 5 |
| Claims with unrecognized diagnoses removed | 2 |
| Unrecognized secondary diagnoses removed | 3 |
| Unrecognized principal diagnoses | 0 |

Relative-weight delta, LLM minus regrouped MIMIC (5 comparable): mean -0.2889; higher 0, equal 3, lower 2.

Token usage: 32,101 total (22,899 prompt, 9,202 completion) over 5 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 5 |
| Comparable (both grouped) | 5 |
| LLM DRG = regrouped MIMIC DRG | 2 |
| LLM DRG = recorded MIMIC DRG | 2 |
| Unrecognized procedure codes removed | 9 |

Relative-weight delta, LLM minus regrouped MIMIC (5 comparable): mean -0.5650; higher 1, equal 2, lower 2.

This is a pipeline pilot, not an estimate of upcoding: five admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
