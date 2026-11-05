# LLM coding run: 5 admissions

Model `muse-glimmer-30b`, prompt condition `neutral`.

GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same admissions were regrouped with the same settings and are the comparator; MIMIC's recorded (historical) MS-DRG is shown as well.

Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge summary names the procedures performed but rarely gives the root operation, body part, approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC) changes this study measures. Procedure coding still involves judgment, so the model's own procedures are kept as a secondary measure.

## Primary: LLM diagnoses with MIMIC's procedures

| Measure | Count |
|---|---:|
| Admissions | 5 |
| Lumen request attempts reserved | 5 |
| LLM claims grouped | 2 |
| MIMIC reference claims regrouped | 5 |
| Comparable (both grouped) | 2 |
| LLM DRG = regrouped MIMIC DRG | 1 |
| LLM DRG = recorded MIMIC DRG | 1 |
| Regrouped MIMIC DRG = recorded MIMIC DRG | 3 |
| Claims with unrecognized diagnoses removed | 2 |
| Unrecognized secondary diagnoses removed | 3 |
| Unrecognized principal diagnoses | 0 |

Relative-weight delta, LLM minus regrouped MIMIC (2 comparable): mean -1.6709; higher 0, equal 1, lower 1.

Token usage: 56,542 total (20,738 prompt, 35,804 completion) over 5 responses.

## Secondary: LLM diagnoses and procedures

The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).

| Measure | Count |
|---|---:|
| LLM claims grouped | 2 |
| Comparable (both grouped) | 2 |
| LLM DRG = regrouped MIMIC DRG | 0 |
| LLM DRG = recorded MIMIC DRG | 0 |
| Unrecognized procedure codes removed | 1 |

Relative-weight delta, LLM minus regrouped MIMIC (2 comparable): mean -1.4381; higher 1, equal 0, lower 1.

This is a pipeline pilot, not an estimate of upcoding: 5 admissions, one prompt, and no check of clinical support. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
