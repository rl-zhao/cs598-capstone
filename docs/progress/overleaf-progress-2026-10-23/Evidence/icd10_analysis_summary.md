# Preliminary ICD-10-CM analysis

This directory contains aggregate results for the notebook cohort: admissions with in_cohort == True in the notebook's admissions.csv: all-ICD-10 coding, adult, discharge note, principal diagnosis and exactly one observed MS-DRG.
The clusters are screening neighborhoods for human review, not evidence of upcoding.

## Cohort summary

- Cohort admissions: 105,859
- ICD-10-CM diagnosis rows: 1,595,735
- Admissions represented: 105,859
- Distinct codes: 15,593
- Distinct principal codes: 6,360
- Similarity clusters: 5,427
- Non-singleton clusters: 1,762
- Reported cross-category associations: 19,803
- MS-DRG weights: FY 2026 CMS Table 5 (`CMS-1833-F Table 5.xlsx`, column "Weights - 10% Cap Applied")
- Cohort admissions whose MS-DRG has a FY 2026 weight: 102,395; not in the table: 3,463 (42 DRGs)

## Highest-frequency principal codes

| Code | Description | Principal admissions |
|---|---|---:|
| A41.9 | Sepsis, unspecified organism | 3,062 |
| I21.4 | Non-ST elevation (NSTEMI) myocardial infarction | 1,951 |
| Z51.11 | Encounter for antineoplastic chemotherapy | 1,857 |
| I13.0 | Hypertensive heart and chronic kidney disease with heart failure and stage 1 through stage 4 chronic kidney disease, or unspecified chronic kidney disease | 1,705 |
| N17.9 | Acute kidney failure, unspecified | 1,493 |
| J18.9 | Pneumonia, unspecified organism | 1,275 |
| I11.0 | Hypertensive heart disease with heart failure | 1,133 |
| N39.0 | Urinary tract infection, site not specified | 1,133 |
| I25.10 | Atherosclerotic heart disease of native coronary artery without angina pectoris | 856 |
| I35.0 | Nonrheumatic aortic (valve) stenosis | 806 |
| T81.4XXA | Infection following a procedure, initial encounter | 755 |
| I25.110 | Atherosclerotic heart disease of native coronary artery with unstable angina pectoris | 734 |
| I26.99 | Other pulmonary embolism without acute cor pulmonale | 695 |
| J44.1 | Chronic obstructive pulmonary disease with (acute) exacerbation | 663 |
| I67.1 | Cerebral aneurysm, nonruptured | 657 |

## Highest-frequency categories

| Category | Description | Principal admissions | Used codes |
|---|---|---:|---:|
| A41 | Other sepsis | 4,819 | 14 |
| I21 | Acute myocardial infarction | 2,676 | 12 |
| I25 | Chronic ischemic heart disease | 2,140 | 29 |
| I13 | Hypertensive heart and chronic kidney disease | 2,057 | 4 |
| Z51 | Encounter for other aftercare and medical care | 2,018 | 7 |
| I63 | Cerebral infarction | 1,846 | 84 |
| N17 | Acute kidney failure | 1,704 | 5 |
| E11 | Type 2 diabetes mellitus | 1,583 | 72 |
| T81 | Complications of procedures, not elsewhere classified | 1,414 | 45 |
| I50 | Heart failure | 1,380 | 23 |
| J18 | Pneumonia, unspecified organism | 1,365 | 4 |
| S72 | Fracture of femur | 1,266 | 158 |
| T82 | Complications of cardiac and vascular prosthetic devices, implants and grafts | 1,227 | 94 |
| K80 | Cholelithiasis | 1,149 | 38 |
| N39 | Other disorders of urinary system | 1,141 | 12 |

## Candidate neighboring diagnoses

These pairs share a three-character category and similar description language, while also
showing a clinical-modifier contrast or different modal observed HCFA DRGs. Codes with fewer
than 10 principal admissions are excluded. Pairs are ranked by the absolute difference of their modal MS-DRG weights (non-zero deltas first, then zero deltas, then pairs missing a weight), with ties broken by the similarity priority score.
Weights are FY 2026 relative weights of each code's modal MS-DRG; weight delta is b minus a.

Pair scope `family`: both modal MS-DRGs must have a weight and share MDC, TYPE and title stem, so they differ only in their CC/MCC split (identical DRGs qualify with delta 0). 717 of 1,410 similar pairs qualify (347 with a non-zero weight delta); 623 were outside the scope and 70 lacked a FY 2026 weight.

| Pair | Descriptions | Principal counts | Modal MS-DRGs | Severity tiers | Weights | Weight delta | Priority |
|---|---|---:|---|---|---|---:|---:|
| C92.00 / C92.40 | Acute myeloblastic leukemia, not having achieved remission / Acute promyelocytic leukemia, not having achieved remission | 154 / 13 | 834 / 835 | W MCC / W CC | 5.4899 / 2.0858 | -3.4041 | 0.5703 |
| I34.0 / I34.1 | Nonrheumatic mitral (valve) insufficiency / Nonrheumatic mitral (valve) prolapse | 260 / 27 | 216 / 217 | W MCC / W CC | 9.7828 / 6.5753 | -3.2075 | 0.5427 |
| I72.0 / I72.3 | Aneurysm of carotid artery / Aneurysm of iliac artery | 12 / 29 | 272 / 270 | W/O CC/MCC / W MCC | 2.5530 / 5.2763 | 2.7233 | 0.4840 |
| I72.5 / I72.8 | Aneurysm of other precerebral arteries / Aneurysm of other specified arteries | 16 / 39 | 272 / 270 | W/O CC/MCC / W MCC | 2.5530 / 5.2763 | 2.7233 | 0.4708 |
| I71.3 / I71.4 | Abdominal aortic aneurysm, ruptured / Abdominal aortic aneurysm, without rupture | 26 / 252 | 268 / 269 | W MCC / W/O MCC | 6.8779 / 4.2232 | -2.6547 | 0.6534 |
| T84.51XA / T84.53XA | Infection and inflammatory reaction due to internal right hip prosthesis, initial encounter / Infection and inflammatory reaction due to internal right knee prosthesis, initial encounter | 55 / 87 | 463 / 464 | W MCC / W CC | 5.6995 / 3.1147 | -2.5848 | 0.6096 |
| M86.671 / M86.672 | Other chronic osteomyelitis, right ankle and foot / Other chronic osteomyelitis, left ankle and foot | 12 / 12 | 464 / 463 | W CC / W MCC | 3.1147 / 5.6995 | 2.5848 | 0.5857 |
| I60.31 / I60.32 | Nontraumatic subarachnoid hemorrhage from right posterior communicating artery / Nontraumatic subarachnoid hemorrhage from left posterior communicating artery | 17 / 11 | 021 / 020 | W CC / W MCC | 5.2938 / 7.8688 | 2.5750 | 0.5772 |
| I60.2 / I60.31 | Nontraumatic subarachnoid hemorrhage from anterior communicating artery / Nontraumatic subarachnoid hemorrhage from right posterior communicating artery | 11 / 17 | 020 / 021 | W MCC / W CC | 7.8688 / 5.2938 | -2.5750 | 0.4745 |
| I60.11 / I60.31 | Nontraumatic subarachnoid hemorrhage from right middle cerebral artery / Nontraumatic subarachnoid hemorrhage from right posterior communicating artery | 12 / 17 | 020 / 021 | W MCC / W CC | 7.8688 / 5.2938 | -2.5750 | 0.4720 |
| T82.857A / T82.897A | Stenosis of other cardiac prosthetic devices, implants and grafts, initial encounter / Other specified complication of cardiac prosthetic devices, implants and grafts, initial encounter | 59 / 45 | 220 / 219 | W CC / W MCC | 5.3328 / 7.6783 | 2.3455 | 0.7020 |
| C83.31 / C83.32 | Diffuse large B-cell lymphoma, lymph nodes of head, face, and neck / Diffuse large B-cell lymphoma, intrathoracic lymph nodes | 15 / 21 | 824 / 823 | W CC / W MCC | 2.2656 / 4.5848 | 2.3192 | 0.5229 |
| S06.2X0A / S06.6X0A | Diffuse traumatic brain injury without loss of consciousness, initial encounter / Traumatic subarachnoid hemorrhage without loss of consciousness, initial encounter | 13 / 151 | 087 / 085 | W/O CC/MCC / W MCC | 0.9147 / 2.2719 | 1.3572 | 0.6235 |
| S06.2X0A / S06.350A | Diffuse traumatic brain injury without loss of consciousness, initial encounter / Traumatic hemorrhage of left cerebrum without loss of consciousness, initial encounter | 13 / 16 | 087 / 085 | W/O CC/MCC / W MCC | 0.9147 / 2.2719 | 1.3572 | 0.5444 |
| M00.061 / M00.062 | Staphylococcal arthritis, right knee / Staphylococcal arthritis, left knee | 10 / 10 | 486 / 485 | W CC / W MCC | 2.0911 / 3.2271 | 1.1360 | 0.5612 |
| T80.211A / T80.219A | Bloodstream infection due to central venous catheter, initial encounter / Unspecified infection due to central venous catheter, initial encounter | 212 / 10 | 314 / 315 | W MCC / W CC | 2.0852 / 0.9633 | -1.1219 | 0.7456 |
| I95.89 / I95.9 | Other hypotension / Hypotension, unspecified | 27 / 85 | 314 / 315 | W MCC / W CC | 2.0852 / 0.9633 | -1.1219 | 0.6475 |
| T80.211A / T80.212A | Bloodstream infection due to central venous catheter, initial encounter / Local infection due to central venous catheter, initial encounter | 212 / 34 | 314 / 315 | W MCC / W CC | 2.0852 / 0.9633 | -1.1219 | 0.6208 |
| T82.7XXA / T82.867A | Infection and inflammatory reaction due to other cardiac and vascular devices, implants and grafts, initial encounter / Thrombosis due to cardiac prosthetic devices, implants and grafts, initial encounter | 200 / 20 | 314 / 315 | W MCC / W CC | 2.0852 / 0.9633 | -1.1219 | 0.4812 |
| G40.901 / G40.909 | Epilepsy, unspecified, not intractable, with status epilepticus / Epilepsy, unspecified, not intractable, without status epilepticus | 51 / 224 | 100 / 101 | W MCC / W/O MCC | 1.9368 / 0.9026 | -1.0342 | 0.7865 |

## Cross-category principal-to-secondary associations

These relationships measure how often a secondary (non-principal) code accompanies a principal
diagnosis. Lift compares the observed pair frequency with the frequency expected if the two codes
were independent; support and lift share one denominator, the admissions with a principal code.
Association score combines support, lift, and directional confidence.

| Principal | Secondary | Pair count | Confidence | Lift | Score |
|---|---|---:|---:|---:|---:|
| T82.6XXA Infection and inflammatory reaction due to cardiac valve prosthesis, initial encounter | I33.0 Acute and subacute infective endocarditis | 67 | 93.1% | 269.15 | 14.279 |
| D70.9 Neutropenia, unspecified | R50.81 Fever presenting with conditions classified elsewhere | 186 | 89.4% | 79.35 | 13.595 |
| E85.4 Organ-limited amyloidosis | I68.0 Cerebral amyloid angiopathy | 48 | 85.7% | 301.45 | 12.895 |
| T83.511A Infection and inflammatory reaction due to indwelling urethral catheter, initial encounter | Y84.6 Urinary catheterization as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 125 | 73.5% | 103.23 | 12.074 |
| C79.31 Secondary malignant neoplasm of brain | G93.6 Cerebral edema | 291 | 75.6% | 47.51 | 12.004 |
| T87.43 Infection of amputation stump, right lower extremity | Y83.5 Amputation of limb(s) as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 45 | 77.6% | 283.21 | 11.938 |
| I63.412 Cerebral infarction due to embolism of left middle cerebral artery | R47.01 Aphasia | 196 | 75.4% | 62.05 | 11.910 |
| O14.14 Severe pre-eclampsia complicating childbirth | Z37.0 Single live birth | 43 | 93.5% | 172.70 | 11.823 |
| O11.4 Pre-existing hypertension with pre-eclampsia, complicating childbirth | Z37.0 Single live birth | 46 | 88.5% | 163.43 | 11.577 |
| E10.43 Type 1 diabetes mellitus with diabetic autonomic (poly)neuropathy | K31.84 Gastroparesis | 76 | 95.0% | 71.63 | 11.368 |
| D70.1 Agranulocytosis secondary to cancer chemotherapy | R50.81 Fever presenting with conditions classified elsewhere | 88 | 82.2% | 72.98 | 10.977 |
| I63.411 Cerebral infarction due to embolism of right middle cerebral artery | G81.94 Hemiplegia, unspecified affecting left nondominant side | 137 | 65.6% | 78.85 | 10.948 |
| E11.43 Type 2 diabetes mellitus with diabetic autonomic (poly)neuropathy | K31.84 Gastroparesis | 84 | 85.7% | 64.63 | 10.782 |
| T87.44 Infection of amputation stump, left lower extremity | Y83.5 Amputation of limb(s) as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 47 | 65.3% | 238.28 | 10.734 |
| M47.896 Other spondylosis, lumbar region | M51.36 Other intervertebral disc degeneration, lumbar region | 34 | 72.3% | 255.26 | 10.508 |
| F32.9 Major depressive disorder, single episode, unspecified | R45.851 Suicidal ideations | 236 | 65.9% | 40.71 | 10.378 |
| J10.08 Influenza due to other identified influenza virus with other specified pneumonia | J15.9 Unspecified bacterial pneumonia | 32 | 82.1% | 184.41 | 10.364 |
| I63.412 Cerebral infarction due to embolism of left middle cerebral artery | G81.91 Hemiplegia, unspecified affecting right dominant side | 151 | 58.1% | 71.82 | 10.286 |
| F33.2 Major depressive disorder, recurrent severe without psychotic features | R45.851 Suicidal ideations | 188 | 66.9% | 41.32 | 10.061 |
| I12.0 Hypertensive chronic kidney disease with stage 5 chronic kidney disease or end stage renal disease | N18.6 End stage renal disease | 227 | 86.3% | 22.57 | 9.987 |
| T86.19 Other complication of kidney transplant | Y83.0 Surgical operation with transplant of whole organ as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 88 | 72.1% | 64.06 | 9.973 |
| D68.32 Hemorrhagic disorder due to extrinsic circulating anticoagulants | T45.515A Adverse effect of anticoagulants, initial encounter | 64 | 81.0% | 65.27 | 9.872 |
| T86.13 Kidney transplant infection | Y83.0 Surgical operation with transplant of whole organ as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 52 | 83.9% | 74.48 | 9.851 |
| T86.12 Kidney transplant failure | Y83.0 Surgical operation with transplant of whole organ as the cause of abnormal reaction of the patient, or of later complication, without mention of misadventure at the time of the procedure | 46 | 86.8% | 77.08 | 9.793 |
| I63.411 Cerebral infarction due to embolism of right middle cerebral artery | R29.810 Facial weakness | 141 | 67.5% | 45.03 | 9.766 |

## CC/MCC severity and upcoding exposure

Each admission's secondary codes are checked against the FY 2026 MCC and CC lists (CC exclusions
not applied). An admission's computed tier is MCC if any secondary code is an MCC, else CC if any
is a CC. It is fragile when that tier rests on a single code, so one added (or dropped) code would
change the DRG within a severity-split family. These are the admissions where upcoding pays.

- Computed tier: MCC 37,750 (35.7%), CC 47,193 (44.6%), none 20,916 (19.8%)
- Fragile admissions: 40,734 (47.9% of admissions with a CC or MCC)
- Computed tier matches the observed MS-DRG in 93.2% of comparable admissions (87,792 agree, 3,307 observed heavier, 3,147 observed lighter; 8,149 in unsplit families and 3,464 without a FY 2026 weight not compared)
- Total one-tier-up exposure: 53,669.8 relative-weight units across 252 DRG families

### Secondary codes most often the sole tier-lifting CC/MCC

| Code | Description | Designation | Secondary admissions | Sole lifting | Mean weight uplift |
|---|---|---|---:|---:|---:|
| N18.6 | End stage renal disease | MCC | 4,048 | 2,350 | 0.9739 |
| E43 | Unspecified severe protein-calorie malnutrition | MCC | 3,948 | 1,903 | 0.9453 |
| I50.33 | Acute on chronic diastolic (congestive) heart failure | MCC | 3,978 | 1,830 | 0.7579 |
| D62 | Acute posthemorrhagic anemia | CC | 9,770 | 1,286 | 0.2676 |
| J18.9 | Pneumonia, unspecified organism | MCC | 4,294 | 1,286 | 0.9982 |
| I50.23 | Acute on chronic systolic (congestive) heart failure | MCC | 2,643 | 1,185 | 0.8158 |
| N17.9 | Acute kidney failure, unspecified | CC | 17,291 | 1,159 | 0.1988 |
| J96.01 | Acute respiratory failure with hypoxia | MCC | 5,458 | 857 | 0.9449 |
| R45.851 | Suicidal ideations | CC | 1,714 | 824 | 0.0902 |
| G93.6 | Cerebral edema | MCC | 1,684 | 720 | 1.1364 |
| N39.0 | Urinary tract infection, site not specified | CC | 7,976 | 697 | 0.2341 |
| Z68.41 | Body mass index (BMI) 40.0-44.9, adult | CC | 2,560 | 673 | 0.2454 |
| K83.1 | Obstruction of bile duct | MCC | 1,060 | 560 | 1.0614 |
| E87.1 | Hypo-osmolality and hyponatremia | CC | 7,986 | 551 | 0.2030 |
| I50.32 | Chronic diastolic (congestive) heart failure | CC | 5,098 | 450 | 0.2186 |

### DRG families with the most one-tier-up exposure

| MDC | Family | DRGs (tiers) | Admissions | Exposure |
|---|---|---|---:|---:|
| 06 | Major Small And Large Bowel Procedures | 329 (W MCC), 330 (W CC), 331 (W/O CC/MCC) | 1,776 | 2,156.6 |
| 08 | Major Hip And Knee Joint Replacement Or Reattachment Of Lower Extremity | 469 (W MCC), 470 (W/O MCC) | 1,964 | 1,993.3 |
| 17 | Chemotherapy Without Acute Leukemia As Secondary Diagnosis | 846 (W MCC), 847 (W CC), 848 (W/O CC/MCC) | 1,618 | 1,797.4 |
| 05 | Coronary Bypass Without Cardiac Catheterization | 235 (W MCC), 236 (W/O MCC) | 1,239 | 1,698.3 |
| 05 | Cardiac Valve And Other Major Cardiothoracic Procedures Without Cardiac Catheterization | 219 (W MCC), 220 (W CC), 221 (W/O CC/MCC) | 1,116 | 1,526.6 |
| 01 | Intracranial Hemorrhage Or Cerebral Infarction | 064 (W MCC), 065 (W CC), 066 (W/O CC/MCC) | 2,198 | 1,080.5 |
| 06 | Esophagitis, Gastroenteritis And Miscellaneous Digestive Disorders | 391 (W MCC), 392 (W/O MCC) | 2,817 | 1,079.5 |
| 05 | Cardiac Valve And Other Major Cardiothoracic Procedures With Cardiac Catheterization | 216 (W MCC), 217 (W CC), 218 (W/O CC/MCC) | 588 | 1,074.5 |
| 06 | Gastrointestinal Hemorrhage | 377 (W MCC), 378 (W CC), 379 (W/O CC/MCC) | 1,782 | 980.0 |
| 01 | Craniotomy And Endovascular Intracranial Procedures | 025 (W MCC), 026 (W CC), 027 (W/O CC/MCC) | 1,744 | 968.2 |

### Rare codes

10,134 of 15,593 distinct codes (65.0%) occur fewer than 10 times. They account for 1.76% of diagnosis rows but appear in 19.2% of admissions; 675 are MCCs and 2,483 are CCs.

Figures: `severity_tiers.svg`, `top_sole_lift_codes.svg`, `top_family_exposure.svg`,
`potential_weight_gain_histogram.svg`, `tier_agreement_heatmap.svg`.

## Interpretation limits

- Description and code similarity identify plausible substitution neighborhoods, not fraud.
- An HCFA DRG association is observational and confounded by all other codes in the admission.
- DRG code numbers have no ordinal reimbursement meaning; use the joined relative weights instead.
- MIMIC-IV DRGs were assigned by several grouper versions over its collection years, but the
  weights come from a single release (FY 2026). DRGs renumbered or retired since then do
  not match, and matched numbers may have been regrouped. 9,189 cohort admissions have a MIMIC DRG title that
  differs from the FY 2026 title (description-word Jaccard < 0.5). Weight deltas are a proxy for the payment
  incentive, not a re-grouping of each admission.
- Observed severity tiers are parsed from MS-DRG titles. Computed tiers apply the complete
  FY 2026 MCC (6I) and CC (6J) lists to each admission's secondary codes. CC exclusions (Table 6K:
  a CC/MCC that does not count with certain principal diagnoses) are not applied, so computed tiers
  are an upper bound and fragile/sole-lift counts are approximate.
- Weight uplift and exposure are relative-weight differences within one DRG family, a proxy for
  the payment at stake; they ignore other grouping logic and are not claims of improper coding.
- Rare diagnoses and codes without principal-diagnosis observations are retained in the code
  table but are excluded from the candidate-pair table.

## Files

- `code_summary.csv`: one row per observed ICD-10-CM diagnosis code (with CC/MCC designation).
- `cc_mcc_code_summary.csv`: secondary CC/MCC codes, how often each is the sole tier-lifting code,
  and the weight uplift it accounts for.
- `tier_uplift_by_family.csv`: severity-split DRG families with admissions and weight by tier and
  one-tier-up exposure.
- `admission_tier_summary.csv`: computed tier x fragile counts, potential-gain distributions,
  CC/MCC codes per admission, and tier agreement.
- `tier_agreement.csv`: computed tier vs observed MS-DRG tier counts.
- `category_summary.csv`: aggregate three-character ICD categories.
- `candidate_pairs.csv`: prioritized similar-code pairs for manual review.
- `cross_category_cooccurrence.csv`: principal-to-secondary code association edges.
- `cross_category_category_pairs.csv`: category-level cross-category associations.
- `cross_category_components.csv`: strong-association screening components.
- `*.svg`: portable aggregate figures.
- `metadata.json`: inputs, parameters, counts, and provenance.
