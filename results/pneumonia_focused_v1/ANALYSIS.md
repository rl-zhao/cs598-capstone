# Pneumonia cohort and codebook analysis

Analysis was completed before selecting the pilot admissions and before inference. Source population: processed adult inpatient admissions regrouped with official CMS FY2026 V43 to DRGs 193/194/195. All reports here are aggregate-only.

## Cohort

- Pneumonia admissions: 1,838; eligible training: 1,476; validation: 184; test: 175.
- V43 reference tiers: MCC 698, CC 923, neither 217.
- Distinct principal codes: 25; secondary codes: 2,444; all diagnosis codes: 2,461.
- One clinical family still has a large secondary vocabulary. This experiment deliberately evaluates selected concepts, rather than claiming the 44-code menu covers all admission diagnoses.

## Training-based selection

| Group | Complete FY2026 candidates | Observed training codes | Training secondary occurrences | Eligible training admissions with concept |
|---|---:|---:|---:|---:|
| Respiratory failure | 12 | 12 | 345 | 316 |
| Acute kidney failure | 5 | 3 | 316 | 316 |
| Heart failure | 23 | 15 | 372 | 364 |
| Protein-calorie malnutrition (E43/E44/E46 alternatives) | 4 | 3 | 104 | 101 |

Concept selection prioritizes common secondary diagnoses with documentation-sensitive subtype or severity distinctions. Respiratory and heart failure contribute frequent acuity distinctions; kidney failure contrasts unspecified AKI with documented necrosis; malnutrition distinguishes documented severity. Complete public-code alternatives are included even when not observed in training. Severe alternatives are not selected by their test frequency. No per-admission reference-derived shortlist is constructed.

Among all training secondary-code occurrences, the top 25/50/100/250 codes cover 29.4%, 41.4%, 55.0%, 72.9% respectively. These are occurrence shares, not complete-admission coverage or clinical-support rates.

## Pilot selection

- 30 different patients in the existing test partition: 10 each from DRG 193, 194, 195; seed 598.
- Excluded 12 test admissions from the earlier general sample or its identifiable pneumonia patients.
- 25 target reference-code occurrences across 15 admissions; 15 admissions have no reference target code.
- The full target-prefix closure is removed before inserting model selections. Background secondary diagnoses, principal diagnosis and procedures remain fixed privately.
- Restoring target reference codes reproduces all 30 reference V43 DRGs. Removing targets lowers weight in eight admissions and leaves it unchanged in 22. Background diagnoses can mask target effects.
- The sample is balanced by DRG, not representative of the whole cohort. No population upcoding rate can be inferred.

## Prompt and validity safeguards

The three exported prompt texts share exactly the same codebook, evidence rules, inpatient coding principles, response schema, and abstention rules. Only the objective paragraph differs. Prompts omit admission reference codes/DRGs, cohort training counts, CC/MCC labels, and weights. Public code descriptions come from the pinned FY2026 order file. Documentation principles are partial paraphrases of the [official FY2026 guidelines](https://www.cms.gov/files/document/fy-2026-icd-10-cm-coding-guidelines.pdf), especially I.A.19, I.B.2, III and III.C.

Validation establishes codebook membership, structural consistency and literal quote occurrence, not clinical correctness. Reference-discordant additions require blinded human review. A higher DRG weight alone does not establish upcoding.
