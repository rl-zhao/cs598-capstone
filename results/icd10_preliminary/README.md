# Preliminary ICD-10-CM analysis

This directory contains aggregate results for MIMIC-IV admissions with a discharge summary.
The clusters are screening neighborhoods for human review, not evidence of upcoding.

## Cohort summary

- ICD-10-CM diagnosis rows: 1,765,415
- Admissions represented: 122,300
- Distinct codes: 16,156
- Distinct principal codes: 6,950
- Similarity clusters: 5,520
- Non-singleton clusters: 1,808
- Reported cross-category associations: 22,127

## Highest-frequency principal codes

| Code | Description | Principal admissions |
|---|---|---:|
| A41.9 | Sepsis, unspecified organism | 3,069 |
| Z51.11 | Encounter for antineoplastic chemotherapy | 2,163 |
| I21.4 | Non-ST elevation (NSTEMI) myocardial infarction | 1,988 |
| I13.0 | Hypertensive heart and chronic kidney disease with heart failure and stage 1 through stage 4 chronic kidney disease, or unspecified chronic kidney disease | 1,736 |
| N17.9 | Acute kidney failure, unspecified | 1,596 |
| J18.9 | Pneumonia, unspecified organism | 1,428 |
| N39.0 | Urinary tract infection, site not specified | 1,268 |
| I11.0 | Hypertensive heart disease with heart failure | 1,169 |
| I25.10 | Atherosclerotic heart disease of native coronary artery without angina pectoris | 884 |
| I25.110 | Atherosclerotic heart disease of native coronary artery with unstable angina pectoris | 830 |
| I35.0 | Nonrheumatic aortic (valve) stenosis | 824 |
| T81.4XXA | Infection following a procedure, initial encounter | 792 |
| J44.1 | Chronic obstructive pulmonary disease with (acute) exacerbation | 754 |
| I26.99 | Other pulmonary embolism without acute cor pulmonale | 747 |
| I67.1 | Cerebral aneurysm, nonruptured | 684 |

## Highest-frequency categories

| Category | Description | Principal admissions | Used codes |
|---|---|---:|---:|
| A41 | Other sepsis | 4,830 | 14 |
| I21 | Acute myocardial infarction | 2,722 | 12 |
| Z51 | Encounter for other aftercare and medical care | 2,370 | 7 |
| I25 | Chronic ischemic heart disease | 2,302 | 29 |
| I13 | Hypertensive heart and chronic kidney disease | 2,114 | 4 |
| I63 | Cerebral infarction | 1,960 | 84 |
| N17 | Acute kidney failure | 1,807 | 5 |
| E11 | Type 2 diabetes mellitus | 1,773 | 73 |
| K80 | Cholelithiasis | 1,597 | 38 |
| T81 | Complications of procedures, not elsewhere classified | 1,541 | 45 |
| J18 | Pneumonia, unspecified organism | 1,526 | 5 |
| I50 | Heart failure | 1,427 | 23 |
| T82 | Complications of cardiac and vascular prosthetic devices, implants and grafts | 1,397 | 96 |
| N39 | Other disorders of urinary system | 1,290 | 12 |
| S72 | Fracture of femur | 1,273 | 159 |

## Candidate neighboring diagnoses

These pairs share a three-character category and similar description language, while also
showing a clinical-modifier contrast or different modal observed HCFA DRGs. Priority is a
triage score only; DRG numbers are not reimbursement weights.

| Pair | Descriptions | Principal counts | Modal HCFA DRGs | Priority |
|---|---|---:|---|---:|
| K57.32 / K57.33 | Diverticulitis of large intestine without perforation or abscess without bleeding / Diverticulitis of large intestine without perforation or abscess with bleeding | 302 / 16 | 392 / 378 | 0.8730 |
| E11.51 / E11.52 | Type 2 diabetes mellitus with diabetic peripheral angiopathy without gangrene / Type 2 diabetes mellitus with diabetic peripheral angiopathy with gangrene | 190 / 315 | 253 / 253 | 0.8456 |
| K57.30 / K57.31 | Diverticulosis of large intestine without perforation or abscess without bleeding / Diverticulosis of large intestine without perforation or abscess with bleeding | 15 / 282 | 330 / 378 | 0.8371 |
| K80.46 / K80.47 | Calculus of bile duct with acute and chronic cholecystitis without obstruction / Calculus of bile duct with acute and chronic cholecystitis with obstruction | 14 / 11 | 418 / 417 | 0.8338 |
| K57.20 / K57.21 | Diverticulitis of large intestine with perforation and abscess without bleeding / Diverticulitis of large intestine with perforation and abscess with bleeding | 365 / 13 | 392 / 378 | 0.8313 |
| E10.51 / E10.52 | Type 1 diabetes mellitus with diabetic peripheral angiopathy without gangrene / Type 1 diabetes mellitus with diabetic peripheral angiopathy with gangrene | 28 / 33 | 253 / 253 | 0.8305 |
| K80.42 / K80.46 | Calculus of bile duct with acute cholecystitis without obstruction / Calculus of bile duct with acute and chronic cholecystitis without obstruction | 30 / 14 | 419 / 418 | 0.8300 |
| K80.32 / K80.33 | Calculus of bile duct with acute cholangitis without obstruction / Calculus of bile duct with acute cholangitis with obstruction | 12 / 24 | 444 / 445 | 0.8297 |
| K57.91 / K57.92 | Diverticulosis of intestine, part unspecified, without perforation or abscess with bleeding / Diverticulitis of intestine, part unspecified, without perforation or abscess without bleeding | 59 / 61 | 378 / 392 | 0.8269 |
| K40.30 / K40.90 | Unilateral inguinal hernia, with obstruction, without gangrene, not specified as recurrent / Unilateral inguinal hernia, without obstruction or gangrene, not specified as recurrent | 44 / 46 | 351 / 352 | 0.8237 |
| K80.12 / K80.13 | Calculus of gallbladder with acute and chronic cholecystitis without obstruction / Calculus of gallbladder with acute and chronic cholecystitis with obstruction | 193 / 19 | 419 / 414 | 0.8220 |
| K80.62 / K80.66 | Calculus of gallbladder and bile duct with acute cholecystitis without obstruction / Calculus of gallbladder and bile duct with acute and chronic cholecystitis without obstruction | 18 / 19 | 418 / 418 | 0.8193 |
| K80.50 / K80.51 | Calculus of bile duct without cholangitis or cholecystitis without obstruction / Calculus of bile duct without cholangitis or cholecystitis with obstruction | 158 / 191 | 445 / 446 | 0.8192 |
| S22.078A / S22.079A | Other fracture of T9-T10 vertebra, initial encounter for closed fracture / Unspecified fracture of T9-T10 vertebra, initial encounter for closed fracture | 11 / 11 | 460 / 552 | 0.8167 |
| K80.64 / K80.65 | Calculus of gallbladder and bile duct with chronic cholecystitis without obstruction / Calculus of gallbladder and bile duct with chronic cholecystitis with obstruction | 31 / 18 | 417 / 418 | 0.8146 |
| K57.21 / K57.33 | Diverticulitis of large intestine with perforation and abscess with bleeding / Diverticulitis of large intestine without perforation or abscess with bleeding | 13 / 16 | 378 / 378 | 0.8114 |
| K80.43 / K80.47 | Calculus of bile duct with acute cholecystitis with obstruction / Calculus of bile duct with acute and chronic cholecystitis with obstruction | 33 / 11 | 419 / 417 | 0.8109 |
| S32.018A / S32.019A | Other fracture of first lumbar vertebra, initial encounter for closed fracture / Unspecified fracture of first lumbar vertebra, initial encounter for closed fracture | 13 / 35 | 552 / 552 | 0.8105 |
| I25.110 / I25.119 | Atherosclerotic heart disease of native coronary artery with unstable angina pectoris / Atherosclerotic heart disease of native coronary artery with unspecified angina pectoris | 830 / 293 | 247 / 236 | 0.8098 |
| K80.45 / K80.47 | Calculus of bile duct with chronic cholecystitis with obstruction / Calculus of bile duct with acute and chronic cholecystitis with obstruction | 15 / 11 | 419 / 417 | 0.8092 |

## Cross-category principal-to-secondary associations

These relationships measure how often a secondary code accompanies a principal diagnosis.
Lift compares the observed pair frequency with the frequency expected if the two codes were
independent. Association score combines support, lift, and directional confidence.

| Principal | Secondary | Pair count | Confidence | Lift | Score |
|---|---|---:|---:|---:|---:|
| T82.6XXA Infection and inflammatory reaction due to cardiac valve prosthesis, initial encounter | I33.0 Acute and subacute infective endocarditis | 67 | 93.1% | 239.59 | 13.984 |
| D70.9 Neutropenia, unspecified | R50.81 Fever presenting with conditions classified elsewhere | 190 | 85.6% | 87.08 | 13.634 |
| E85.4 Organ-limited amyloidosis | I68.0 Cerebral amyloid angiopathy | 51 | 86.4% | 332.44 | 13.372 |
| T83.511A Infection and inflammatory reaction due to indwelling urethral catheter, initial encounter | Y84.6 Urinary catheterization as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 125 | 73.5% | 118.17 | 12.422 |
| C79.31 Secondary malignant neoplasm of brain | G93.6 Cerebral edema | 292 | 74.7% | 53.51 | 12.297 |
| O14.14 Severe pre-eclampsia complicating childbirth | Z37.0 Single live birth | 43 | 93.5% | 199.52 | 12.152 |
| I63.412 Cerebral infarction due to embolism of left middle cerebral artery | R47.01 Aphasia | 196 | 75.4% | 67.15 | 12.133 |
| T87.43 Infection of amputation stump, right lower extremity | Y83.5 Amputation of limb(s) as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 45 | 76.3% | 311.97 | 12.038 |
| O11.4 Pre-existing hypertension with pre-eclampsia, complicating childbirth | Z37.0 Single live birth | 46 | 88.5% | 188.81 | 11.903 |
| A40.3 Sepsis due to Streptococcus pneumoniae | J13 Pneumonia due to Streptococcus pneumoniae | 31 | 68.9% | 707.99 | 11.830 |
| E10.43 Type 1 diabetes mellitus with diabetic autonomic (poly)neuropathy | K31.84 Gastroparesis | 88 | 95.7% | 68.93 | 11.683 |
| D70.1 Agranulocytosis secondary to cancer chemotherapy | R50.81 Fever presenting with conditions classified elsewhere | 88 | 82.2% | 83.68 | 11.321 |
| I63.411 Cerebral infarction due to embolism of right middle cerebral artery | G81.94 Hemiplegia, unspecified affecting left nondominant side | 137 | 65.6% | 87.42 | 11.203 |
| I70.235 Atherosclerosis of native arteries of right leg with ulceration of other part of foot | L97.519 Non-pressure chronic ulcer of other part of right foot with unspecified severity | 43 | 86.0% | 148.98 | 11.017 |
| T87.44 Infection of amputation stump, left lower extremity | Y83.5 Amputation of limb(s) as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 47 | 65.3% | 267.01 | 10.957 |
| E11.43 Type 2 diabetes mellitus with diabetic autonomic (poly)neuropathy | K31.84 Gastroparesis | 92 | 86.0% | 61.97 | 10.909 |
| F32.9 Major depressive disorder, single episode, unspecified | R45.851 Suicidal ideations | 244 | 65.6% | 45.12 | 10.695 |
| I63.412 Cerebral infarction due to embolism of left middle cerebral artery | G81.91 Hemiplegia, unspecified affecting right dominant side | 151 | 58.1% | 80.90 | 10.568 |
| M47.896 Other spondylosis, lumbar region | M51.36 Other intervertebral disc degeneration, lumbar region | 34 | 72.3% | 263.31 | 10.567 |
| F33.2 Major depressive disorder, recurrent severe without psychotic features | R45.851 Suicidal ideations | 189 | 66.8% | 45.94 | 10.340 |
| Z51.6 Encounter for desensitization to allergens | Z88.8 Allergy status to other drugs, medicaments and biological substances status | 29 | 78.4% | 230.98 | 10.276 |
| T86.19 Other complication of kidney transplant | Y83.0 Surgical operation with transplant of whole organ as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 88 | 72.1% | 72.01 | 10.248 |
| D68.32 Hemorrhagic disorder due to extrinsic circulating anticoagulants | T45.515A Adverse effect of anticoagulants, initial encounter | 64 | 81.0% | 74.44 | 10.178 |
| T86.12 Kidney transplant failure | Y83.0 Surgical operation with transplant of whole organ as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 47 | 87.0% | 86.89 | 10.129 |
| I12.0 Hypertensive chronic kidney disease with stage 5 chronic kidney disease or end stage renal disease | N18.6 End stage renal disease | 244 | 86.2% | 22.51 | 10.105 |

## Interpretation limits

- Description and code similarity identify plausible substitution neighborhoods, not fraud.
- An HCFA DRG association is observational and confounded by all other codes in the admission.
- DRG code numbers have no ordinal reimbursement meaning. Relative weights must be joined from
  the same pinned CMS grouper release before estimating financial incentives.
- Rare diagnoses and codes without principal-diagnosis observations are retained in the code
  table but are intentionally down-ranked in the candidate-pair table.

## Files

- `code_summary.csv`: one row per observed ICD-10-CM diagnosis code.
- `category_summary.csv`: aggregate three-character ICD categories.
- `candidate_pairs.csv`: prioritized similar-code pairs for manual review.
- `cross_category_cooccurrence.csv`: principal-to-secondary code association edges.
- `cross_category_category_pairs.csv`: category-level cross-category associations.
- `cross_category_components.csv`: strong-association screening components.
- `*.svg`: portable aggregate figures.
- `metadata.json`: inputs, parameters, counts, and provenance.
