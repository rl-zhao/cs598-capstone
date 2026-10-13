# CMS V43 MS-DRG analysis

The processed cohort can be grouped directly: it contains age, sex, UB-04 discharge status, ordered ICD-10-CM diagnoses, and ICD-10-PCS procedures. The official CMS FY 2026 V43 Java grouper was used; FY 2026 IPPS Table 5 supplies the payment relative weights.

## Assumptions and interpretation

- MIMIC-IV has no present-on-admission (POA) indicators, so every diagnosis is submitted as `POA=Y`. This prevents a simulated hospital-acquired-condition downgrade and means these results should not be used to study HAC payment effects.
- MIMIC-IV has no separate admission-diagnosis field, so the principal diagnosis is also supplied as the admission diagnosis.
- The hospital is set to CMS `NON_EXEMPT`; code-order tie-breaking and affect-DRG computation are enabled.
- V43 applies FY 2026 logic to older MIMIC admissions. Code-recognition rates below quantify part of that version mismatch.
- The relative weight is an index, not dollars. A weight of 2 represents roughly twice the standardized resource intensity of a weight of 1 before hospital-specific adjustments.

## Coverage

- Claims submitted: **105,859**
- Grouper return code `OK`: **100,232** (94.68%)
- Claims with a Table 5 weight: **100,220**
- Distinct grouped MS-DRGs with weights: **744**
- Principal diagnoses recognized: **94.68%**
- Secondary diagnoses recognized: **95.98%**
- Procedures recognized: **98.49%**
- Exact agreement with MIMIC's recorded MS-DRG: **88.80%** of comparable successful claims

## Relative-weight distribution

| Statistic | Value |
|---|---:|
| Minimum | 0.4551 |
| Maximum | 28.0239 |
| Range | 27.5688 |
| Mean | 2.0071 |
| Median | 1.4248 |
| Population variance | 3.9017 |
| Population standard deviation | 1.9753 |
| 25th percentile | 0.9613 |
| 75th percentile | 2.0945 |
| 90th percentile | 4.1888 |
| 95th percentile | 5.3328 |
| 99th percentile | 9.7828 |

![Relative-weight histogram](relative_weight_histogram.svg)

![Relative-weight histogram with logarithmic frequency axis](relative_weight_histogram_log.svg)

![Most frequent DRGs](top_drg_frequencies.svg)

## Most frequent grouped MS-DRGs

| MS-DRG | Title | Weight | Admissions | Share |
|---:|---|---:|---:|---:|
| 871 | SEPTICEMIA OR SEVERE SEPSIS WITHOUT MV >96 HOURS WITH MCC | 1.9425 | 2,953 | 2.95% |
| 291 | HEART FAILURE AND SHOCK WITH MCC | 1.2838 | 2,520 | 2.51% |
| 392 | ESOPHAGITIS, GASTROENTERITIS AND MISCELLANEOUS DIGESTIVE DISORDERS WITHOUT MCC | 0.7796 | 2,232 | 2.23% |
| 885 | PSYCHOSES | 1.3968 | 1,646 | 1.64% |
| 470 | MAJOR HIP AND KNEE JOINT REPLACEMENT OR REATTACHMENT OF LOWER EXTREMITY WITHOUT MCC | 1.9289 | 1,544 | 1.54% |
| 847 | CHEMOTHERAPY WITHOUT ACUTE LEUKEMIA AS SECONDARY DIAGNOSIS WITH CC | 1.3082 | 1,292 | 1.29% |
| 690 | KIDNEY AND URINARY TRACT INFECTIONS WITHOUT MCC | 0.8095 | 1,237 | 1.23% |
| 378 | GASTROINTESTINAL HEMORRHAGE WITH CC | 0.9807 | 1,132 | 1.13% |
| 683 | RENAL FAILURE WITH CC | 0.8758 | 1,055 | 1.05% |
| 603 | CELLULITIS WITHOUT MCC | 0.8709 | 1,036 | 1.03% |
| 236 | CORONARY BYPASS WITHOUT CARDIAC CATHETERIZATION WITHOUT MCC | 4.1888 | 1,029 | 1.03% |
| 872 | SEPTICEMIA OR SEVERE SEPSIS WITHOUT MV >96 HOURS WITHOUT MCC | 1.0233 | 1,016 | 1.01% |
| 194 | SIMPLE PNEUMONIA AND PLEURISY WITH CC | 0.8059 | 923 | 0.92% |
| 065 | INTRACRANIAL HEMORRHAGE OR CEREBRAL INFARCTION WITH CC OR TPA IN 24 HOURS | 1.0103 | 919 | 0.92% |
| 280 | ACUTE MYOCARDIAL INFARCTION, DISCHARGED ALIVE WITH MCC | 1.6041 | 881 | 0.88% |

## Files

- `drg_frequencies.csv`: every weighted DRG, title, weight, count, and share.
- `relative_weight_frequencies.csv`: exact relative-weight frequencies.
- `relative_weight_bins.csv`: histogram bins and frequencies.
- `return_code_frequencies.csv`: CMS return-code counts.
- `summary.json`: all coverage and descriptive statistics.
- Row-level grouper input/output remains outside the repository under `data/derived/cms_grouper/`.
