# Reference files

Public CMS files used by the analysis. They are US-government publications with no redistribution
restrictions, committed here so results can be reproduced without re-downloading. All files were
downloaded on 2026-10-13 and are stored unmodified: `.gitattributes` keeps the `.txt` files
byte-for-byte (CMS ships them with CRLF line endings), so the checksums below hold on every platform.

## FY 2026 IPPS final rule (CMS-1833-F)

Source: [FY 2026 IPPS Final Rule Home Page, Tables](https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/fy-2026-ipps-final-rule-home-page#Tables)

| File | Contents | Used by |
|---|---|---|
| `CMS-1833-F Table 5.xlsx` | MS-DRG relative weights (before and after the 10% cap), geometric and arithmetic mean length of stay; the analysis uses "Weights - 10% Cap Applied" | `scripts/analyze_icd10.py` (`--ms-drg-table`) |
| `CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt` | ICD-10-CM codes designated as MCCs | `scripts/analyze_icd10.py` (`--mcc-list`) |
| `CMS-1833-F Table 6J - Complete CC List - FY 2026.txt` | ICD-10-CM codes designated as CCs | `scripts/analyze_icd10.py` (`--cc-list`) |
| `CMS-1833-F Table 6K - Complete List of CC Exclusions - FY 2026.txt` | CC exclusions: principal diagnoses with which a CC/MCC does not count, codes that count only if discharged alive, DRG-specific exclusions | not used yet |

## FY 2026 MS-DRG Grouper V43

Source: [CMS MS-DRG Classifications and Software](https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/ms-drg-classifications-and-software), package `MS-DRG MCE V43 Standalone JARs` (`ms-drg-mce-v43-standalone-jars.zip`).

The following files were extracted from the package into `cms-grouper-v43/`. The source archive
itself is not committed (SHA-256 `26a9c1346933ac95d45e9861a722d2753781ad31546029f42472a51688572fc6`).

| File | Contents | Used by |
|---|---|---|
| `cms-grouper-v43/lib/msdrg-v430-43.0.0.2.jar` | CMS FY 2026 V43.0 R0 grouping logic | `scripts/run_cms_grouper.py` |
| `cms-grouper-v43/lib/msdrg-model-v2-2.10.0.jar` | CMS MS-DRG input/output model | `scripts/run_cms_grouper.py` |
| `cms-grouper-v43/lib/msdrg-binary-access-1.4.2.jar` | CMS binary table access | `scripts/run_cms_grouper.py` |
| `cms-grouper-v43/pbl161_msdrg_java_api.pdf` | CMS Java API reference | implementation reference |
| `cms-grouper-v43/OpenSourceLicenseDisclosures.pdf` | CMS package dependency notices | license reference |

The CMS API guide specifies three external Java dependencies. `protobuf-java-3.25.5.jar` and
`slf4j-api-1.7.36.jar` were downloaded from Maven Central. `gfc-base-api-3.4.9.jar` was compiled
with `javac --release 17` from the
[Solventum GFC Grouper Foundation Classes](https://github.com/solventum-oss/GFC-Grouper-Foundation-Classes)
source at commit `1b8df311f833f4ec8b1224c4047dacb23fcc5e8e`; the downloaded source archive had SHA-256
`7ad60b433ae86f3d55dadcfa84acdae23b6e6505c1c4a2c72c5e7a67c38b5f0f`.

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
2d3de36697b26da1179d8837bfeab3500cce0d46da7d035b0f9fd134f75a6053  cms-grouper-v43/pbl161_msdrg_java_api.pdf
c9177147646105ce003085d9681dcf8a2cb99ec9fea3ec1430a4fedd9f586673  cms-grouper-v43/OpenSourceLicenseDisclosures.pdf
4acb05f45483096070e456dbdc9f22ad439263e8e2d1fb0bee599103e3915d0d  cms-grouper-v43/lib/gfc-base-api-3.4.9.jar
0b526f321f25e2fb4b7f8e3e1877c043e4d2d32b6d90cfc03f26453462d4218f  cms-grouper-v43/lib/msdrg-binary-access-1.4.2.jar
dbd0e1486524f5b22fcb564bf3694218c84a3a8b61659635d80d1b194b2727e2  cms-grouper-v43/lib/msdrg-model-v2-2.10.0.jar
5c45f75b1f7d195deb5f55877df705d462ab6cc84a8db4da2ddc379a9633acaf  cms-grouper-v43/lib/msdrg-v430-43.0.0.2.jar
8540247fad9e06baefa8fb45eb313802d019f485f14300e0f9d6b556ed88e753  cms-grouper-v43/lib/protobuf-java-3.25.5.jar
d3ef575e3e4979678dc01bf1dcce51021493b4d11fb7f1be8ad982877c16a1c0  cms-grouper-v43/lib/slf4j-api-1.7.36.jar
```

Verify from this folder with `sha256sum -c` on the block above.
