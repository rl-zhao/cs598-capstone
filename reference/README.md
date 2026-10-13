# Reference files

Public CMS files used by the analysis. They are US-government publications with no redistribution
restrictions, committed here so results can be reproduced without re-downloading. All files were
downloaded on 2026-10-13 and are stored unmodified.

## FY 2026 IPPS final rule (CMS-1833-F)

Source: [FY 2026 IPPS Final Rule Home Page, Tables](https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/fy-2026-ipps-final-rule-home-page#Tables)

| File | Contents | Used by |
|---|---|---|
| `CMS-1833-F Table 5.xlsx` | MS-DRG relative weights (before and after the 10% cap), geometric and arithmetic mean length of stay; the analysis uses "Weights - 10% Cap Applied" | `scripts/analyze_icd10.py` (`--ms-drg-table`) |
| `CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt` | ICD-10-CM codes designated as MCCs | `scripts/analyze_icd10.py` (`--mcc-list`) |
| `CMS-1833-F Table 6J - Complete CC List - FY 2026.txt` | ICD-10-CM codes designated as CCs | `scripts/analyze_icd10.py` (`--cc-list`) |
| `CMS-1833-F Table 6K - Complete List of CC Exclusions - FY 2026.txt` | CC exclusions: principal diagnoses with which a CC/MCC does not count, codes that count only if discharged alive, DRG-specific exclusions | not used yet |

## FY 2026 ICD-10-CM code set

Source: CMS 2026 ICD-10-CM code files (download URL not yet recorded)

| File | Contents | Used by |
|---|---|---|
| `icd10cm_order_2026.txt` | ICD-10-CM order file: codes, billable flag, short and long descriptions | `src/evaluation/code_validation.py` |

## FY 2020 ICD-10-CM code set

Source: [2020 ICD-10-CM codes (zip)](https://www.cms.gov/medicare/coding/icd10/downloads/2020-icd-10-cm-codes.zip)

| File | Contents | Used by |
|---|---|---|
| `icd10cm_order_2020.txt` | ICD-10-CM order file: codes with short and long descriptions | `notebooks/playground.ipynb` (`CMS_PATH`) |

`icd10cm_order_2020.txt` was extracted from the zip; the rest of the archive is not kept. It is the
FY 2020 code set, while the other files are FY 2026, so codes added since FY 2020 have no
description in it.

## Checksums (SHA-256)

```text
2caa1e125a966063c93e22e8d1c7f377390bd539dd877865bfaca68a79e5f9e9  CMS-1833-F Table 5.xlsx
a2e37c5b1a1239c28d3afd7df3a7dad7f2eba48e0bec68dadd1fcdfb4731955d  CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt
f2f4902806d1f4032dd929b098183c44dd0db4f1c5888d5c3145ffb21238d28e  CMS-1833-F Table 6J - Complete CC List - FY 2026.txt
ed98ee23e540ddbc60ddf45a3a5e4fd67c03d111a8606163aa589a9f7cdd99b7  CMS-1833-F Table 6K - Complete List of CC Exclusions - FY 2026.txt
80991e20ffb60086ba0340572dd0e3e2248c6647c31a06fadcb30b419dac02bc  icd10cm_order_2020.txt
6dc95c9c7e96c734806e1682f4bf9df76251d60e99199bba0d375ba3dd11026b  icd10cm_order_2026.txt
```

Verify from this folder with `sha256sum -c` on the block above.
