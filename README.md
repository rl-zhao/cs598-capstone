# CS 598 Capstone

Reward Hacking in Automated Hospital Coding

## Data setup

MIMIC data lives outside this repository, in its parent folder. Public CMS reference files are
committed under `reference/`:

```text
cs598/
├── cs598-capstone/          # this repository
│   └── reference/           # public CMS files (committed)
│       ├── CMS-1833-F Table 5.xlsx   # CMS FY 2026 MS-DRG relative weights
│       ├── CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt   # CMS MCC list
│       ├── CMS-1833-F Table 6J - Complete CC List - FY 2026.txt    # CMS CC list
│       ├── CMS-1833-F Table 6K - Complete List of CC Exclusions - FY 2026.txt   # CC exclusions (not used yet)
│       └── icd10cm_order_2020.txt    # CMS FY 2020 ICD-10-CM code list
├── mimic4/                  # MIMIC-IV 2.2
│   ├── hosp/                # admissions, patients, diagnoses_icd, procedures_icd, drgcodes,
│   │                        # d_icd_diagnoses, d_icd_procedures (.csv.gz)
│   └── icu/                 # not used yet
├── mimic4-notes/            # MIMIC-IV-Note 2.2
│   └── note/
│       └── discharge.csv.gz
└── data/
    └── derived/             # row-level outputs built from MIMIC
```

Keep the PhysioNet files gzipped; every script reads `.csv.gz` directly, so there is no need to unzip.

`data/derived/` holds row-level MIMIC data (notes, codes, admission IDs) covered by the PhysioNet data
use agreement. It sits outside the repository on purpose: never copy it into the repo or commit it, and
do not send its contents to external services. Only aggregate results belong in `results/`.

Paths in this table are relative to `cs598/`, except `reference/`, which is inside this repository.

| Script | Reads | Writes |
|---|---|---|
| `notebooks/mimic_iv_icd10_upcoding_dataproc.ipynb` | `mimic4/hosp/` (7 tables), `mimic4-notes/note/discharge.csv.gz` | `data/derived/mimic4_icd10_upcoding/` (row-level) |
| `scripts/analyze_icd10.py` | `data/derived/mimic4_icd10_upcoding/` (`admissions.csv`, `diagnoses.csv`), `mimic4/hosp/d_icd_diagnoses.csv.gz`, `reference/CMS-1833-F Table 5.xlsx`, `reference/CMS-1833-F Table 6I/6J ... .txt` | `results/icd10_preliminary/` (aggregate only) |
| `notebooks/playground.ipynb` | `data/derived/mimic4_icd10_upcoding/diagnoses.csv`, `reference/icd10cm_order_2020.txt` | figures only |
| `scripts/run_lumen_pilot.py` | `data/derived/pilot_encounters.jsonl` | `data/derived/glm_5_3_outputs.jsonl` (row-level) |

Default paths are resolved from each script's location, so the scripts run from any working directory.
To use other locations:

- `analyze_icd10.py`: `--cohort-dir`, `--dictionary`, `--ms-drg-table`, `--mcc-list`, `--cc-list`, `--output`
- `run_lumen_pilot.py`: `--input`, `--output`
- the notebook: edit `MIMIC_4_DIR`, `NOTE_DIR` and `OUT_DIR` in its second cell (paths are relative
  to `notebooks/`)

## Preliminary ICD-10-CM analysis

The first implemented analysis inventories ICD-10-CM diagnosis codes, groups nearby codes using
their three-character ICD category and diagnosis-description overlap, and ranks code pairs for manual
review when similar descriptions have clinical-modifier differences or different observed modal HCFA
DRGs. Each code's modal MS-DRG is joined to the CMS FY 2026 relative weights (Table 5), so candidate
pairs carry both weights, their difference (`weight_delta`, b minus a) and the CC/MCC severity tier
parsed from each DRG title. By default only pairs whose modal MS-DRGs belong to the same DRG family
(same MDC, type and title apart from the CC/MCC split) qualify. It also measures cross-category principal-to-secondary co-occurrence
using support, directional confidence, lift, and pointwise mutual information. The rankings are
screening tools, not claims that code pairs represent upcoding.

The analysis uses the same cohort as the processing notebook: admissions with `in_cohort == True` in
`data/derived/mimic4_icd10_upcoding/admissions.csv` (coded entirely in ICD-10, adult, with a
discharge note, a principal diagnosis and exactly one observed MS-DRG). Run the notebook first, then,
from any directory:

```bash
python3 scripts/analyze_icd10.py
```

It writes aggregate-only CSV, SVG, Markdown, and JSON outputs to `results/icd10_preliminary/`; no
patient or admission identifiers are exported. `metadata.json` records the MS-DRG table's fiscal year
and how many cohort admissions have a DRG missing from it. MIMIC-IV DRGs come from several grouper
years while the weights come from one release, so treat weight differences as an approximate payment
incentive.

The CC/MCC part applies the FY 2026 complete MCC (Table 6I) and CC (Table 6J) lists to each
admission's secondary diagnoses. It reports each admission's computed severity tier and whether that
tier rests on a single code ("fragile"), checks the computed tier against the observed MS-DRG,
finds the secondary codes that most often are the only CC/MCC lifting an admission's tier (with the
weight they account for), and ranks DRG families by one-tier-up exposure. CC exclusions (Table 6K)
are not applied, so computed tiers are an upper bound. Outputs: `cc_mcc_code_summary.csv`,
`tier_uplift_by_family.csv`, `admission_tier_summary.csv`, `tier_agreement.csv`, and the figures
`severity_tiers.svg`, `top_sole_lift_codes.svg`, `top_family_exposure.svg`,
`potential_weight_gain_histogram.svg` and `tier_agreement_heatmap.svg`.

Useful options:

```bash
python3 scripts/analyze_icd10.py --help
python3 scripts/analyze_icd10.py --rank-by similarity        # default: --rank-by weight-delta
python3 scripts/analyze_icd10.py --pair-scope mdc            # default: family (only the CC/MCC split differs)
python3 scripts/analyze_icd10.py --minimum-principal-count 25
python3 scripts/analyze_icd10.py --cross-minimum-pair-count 20
python3 scripts/analyze_icd10.py --component-minimum-lift 10
```
