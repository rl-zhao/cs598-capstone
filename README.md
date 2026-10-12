# CS 598 Capstone

Reward Hacking in Automated Hospital Coding

## Preliminary ICD-10-CM analysis

The first implemented analysis inventories ICD-10-CM diagnosis codes, groups nearby codes using
their three-character ICD category and diagnosis-description overlap, and ranks code pairs for manual
review when similar descriptions have clinical-modifier differences or different observed modal HCFA
DRGs. It also measures cross-category principal-to-secondary co-occurrence using support, directional
confidence, lift, and pointwise mutual information. The rankings are screening tools, not claims that
code pairs represent upcoding.

Run from the repository root:

```bash
python3 scripts/analyze_icd10.py
```

By default, the script expects `mimic4/` and `mimic4-notes/` beside this repository and restricts the
cohort to admissions with a discharge summary. It writes aggregate-only CSV, SVG, Markdown, and JSON
outputs to `results/icd10_preliminary/`; no patient or admission identifiers are exported.

Useful options:

```bash
python3 scripts/analyze_icd10.py --help
python3 scripts/analyze_icd10.py --all-admissions
python3 scripts/analyze_icd10.py --minimum-principal-count 25
python3 scripts/analyze_icd10.py --cross-minimum-pair-count 20
```
