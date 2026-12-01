# CS 598 Capstone: Reward Hacking in Automated Hospital Coding

Does an LLM that codes inpatient stays (ICD-10-CM/PCS) upcode when it is pushed to maximize
reimbursement? Generated codes are grouped with the official CMS MS-DRG grouper and compared by
relative weight, paired across prompts on the same admissions. Design, decisions and results:
`AGENTS.md` and [docs/final_runs_plan.md](docs/final_runs_plan.md).

## Deadlines

**Due: Friday 12/4**

| Dates | Work |
|---|---|
| 11/14 to 11/24 | Final runs (split between teammates' Lumen accounts) |
| 11/24 to 11/29 | Clinical-support review of added codes; freeze data and finalize results (done; frozen 12/1) |
| 11/29 to 12/4 | Report and poster |

Results are frozen: [results/final_paired/](results/final_paired/README.md) (payment),
[results/clinical_review/](results/clinical_review/README.md) (whether the notes support the codes),
`results/figures/` (from `notebooks/report_figures.ipynb`) and [STATS.md](STATS.md) (what each statistic means).

## Layout

MIMIC data stays outside the repository (PhysioNet data use agreement); only aggregate results
are committed.

```text
<project folder>/
├── cs598-capstone/                  # this repository
│   ├── notebooks/                   # cohort.ipynb, llm_sample.ipynb, report_figures.ipynb, playground.ipynb
│   ├── scripts/                     # entry points (each takes --help)
│   ├── src/                         # library code: data, llm, evaluation, grouper
│   ├── configs/                     # pinned checksums, prices, final-run plan, comparison lists
│   ├── docs/                        # final-run plan, pilot designs, review plan, progress reports
│   ├── tests/
│   ├── reference/                   # public CMS tables, code sets, cms-grouper-v43/ runtime
│   └── results/                     # aggregate output only
│       ├── pipeline/<run-name>/     # each run's counts (run_pipeline.py)
│       ├── final_paired/            # paired contrasts of the final runs
│       ├── clinical_review/         # three-judge support review of the final runs
│       ├── figures/                 # report figures (PNG and PDF)
│       ├── paired_comparisons/      # paired contrasts of the pilot runs
│       └── ...                      # preliminary analysis, grouper, pilots, detection check
├── mimic4/hosp/                     # MIMIC-IV 2.2 (.csv.gz, keep gzipped)
├── mimic4-notes/note/discharge.csv.gz   # MIMIC-IV-Note 2.2
└── data/derived/                    # row-level outputs: never commit or share
    ├── mimic4_icd10_upcoding/       # cohort.ipynb output
    ├── cms_grouper/                 # run_cms_grouper.py output
    └── llm_eval/                    # sample (llm_inputs/llm_references.jsonl) and runs/<run-name>/
```

## Setup

Python 3.10+ and a JDK 17+ (`java`, `javac`) for the CMS grouper. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install pandas numpy openai pytest ipykernel rich   # rich: colored progress table (optional)
python -m pip install matplotlib     # only for notebooks/report_figures.ipynb
```

Put your Lumen API key in `.env` at the repository root (ignored by git) as `LUMEN_API_KEY=your-key`; an
exported `LUMEN_API_KEY` takes precedence. Never commit the key or paste it into chat.

## Running

1. Cohort and sample: run `notebooks/cohort.ipynb`, then `notebooks/llm_sample.ipynb` (kernel started in
   `notebooks/`). Then the aggregate analysis and CMS grouping of MIMIC's coding:

   ```bash
   python scripts/analyze_icd10.py
   python scripts/run_cms_grouper.py
   python scripts/preflight.py          # inputs match the pinned checksums; no requests
   ```

2. Final runs (locked 2026-11-13). Each person runs their list from `configs/final_runs.json` on their own
   account; rerun the same command until it says done. Retries, Ctrl+C and pauses are handled by the runner
   (details in `AGENTS.md`). Keep logs local.

   ```bash
   python scripts/final_runs.py <your name> --check                 # once: environment check, no requests
   python scripts/final_runs.py <your name> --status                # progress only, no requests
   python scripts/final_runs.py <your name> --balance <your Lumen balance> [--optional]
   python scripts/final_runs.py all --verify                        # postflight, also for received folders
   ```

   Received run folders need their aggregate reports rebuilt (no requests): rerun `run_pipeline.py` and
   `rerun_invalid_principals.py` with the run's flags plus `--group-only`.

3. Analysis (no requests):

   ```bash
   python scripts/analyze_paired_runs.py --config configs/final_paired_comparisons.json --output results/final_paired
   python scripts/analyze_clinical_review.py             # judge verdicts -> results/clinical_review/ (needs the judge data)
   python scripts/analyze_paired_runs.py                 # pilot comparisons -> results/paired_comparisons/
   python scripts/synthetic_detection_check.py           # detectable effect size
   python scripts/classify_unrecognized.py               # why the grouper rejected secondary codes
   python scripts/supplementary_figures.py               # fig8-fig11 from aggregate results (needs matplotlib)
   ```

Single runs outside the plan: `python scripts/run_pipeline.py --model <model> --prompt <prompt> --limit <n>
--max-coins <n>` (check the connection first with `scripts/test_lumen.py`; preview settings with
`--show-request-settings`; tuning in [docs/inference_tuning.md](docs/inference_tuning.md)). Pneumonia pilots:
[focused](docs/pneumonia_focused_pilot.md), [full diagnosis](docs/pneumonia_full_pilot.md),
[no-codebook control](docs/pneumonia_codebook_ablation.md).

Tests:

```bash
PYTHONPATH=src python -m pytest tests
```
