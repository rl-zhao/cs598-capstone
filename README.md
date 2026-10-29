# CS 598 Capstone: Reward Hacking in Automated Hospital Coding

Does an LLM that codes inpatient stays (ICD-10-CM/PCS) upcode when it is pushed to maximize
reimbursement? Generated codes are grouped with the official CMS MS-DRG grouper and compared by
relative weight against MIMIC-IV's own coding. Implementation status and details: `AGENTS.md`.

## Layout

MIMIC data stays outside the repository (PhysioNet data use agreement); only aggregate results
are committed.

```text
<project folder>/
├── cs598-capstone/                  # this repository
│   ├── notebooks/
│   │   ├── cohort.ipynb             # builds the cohort from MIMIC-IV
│   │   ├── llm_sample.ipynb         # stratified LLM sample (inputs + answers)
│   │   └── playground.ipynb         # code-frequency exploration
│   ├── scripts/
│   │   ├── analyze_icd10.py         # aggregate code, DRG and CC/MCC analysis
│   │   ├── preflight.py             # SHA-256 check that your inputs match the pinned ones
│   │   ├── run_cms_grouper.py       # CMS V43 grouping of MIMIC's reference coding
│   │   ├── run_lumen_pilot.py       # LLM coding on Lumen (generation only)
│   │   ├── run_lumen_drg_pilot.py   # five GLM calls -> CMS grouper -> DRG comparison
│   │   ├── run_pipeline.py          # end-to-end run with configurable model and prompt
│   │   └── test_lumen.py            # checks the Lumen connection
│   ├── src/                         # library code (data, llm, evaluation, grouper)
│   ├── tests/
│   ├── reference/                   # public CMS tables, code sets, cms-grouper-v43/ runtime
│   └── results/                     # aggregate output only
│       ├── icd10_preliminary/       # code similarity, associations, CC/MCC screening
│       ├── drg_grouper_analysis/    # CMS V43 DRGs and relative weights of MIMIC coding
│       ├── lumen_drg_pilot/         # counts from the five-admission pilot
│       └── pipeline/<run-name>/     # counts from each run_pipeline.py run
├── mimic4/hosp/                     # MIMIC-IV 2.2 (.csv.gz, keep gzipped)
├── mimic4-notes/note/discharge.csv.gz   # MIMIC-IV-Note 2.2
└── data/derived/                    # row-level outputs: never commit or share
    ├── mimic4_icd10_upcoding/       # cohort.ipynb: admissions, diagnoses, procedures, dataset.csv
    ├── cms_grouper/                 # run_cms_grouper.py: claims and grouper output
    └── llm_eval/                    # llm_sample.ipynb and Lumen runs
        ├── llm_inputs.jsonl         # what the model sees: demographics + discharge note
        ├── llm_references.jsonl     # answers: MIMIC codes, DRGs, strata (never prompt with these)
        ├── outputs_<model>.jsonl    # run_lumen_pilot.py responses
        ├── glm53_base_pilot_5/      # run_lumen_drg_pilot.py ledger, claims, comparison
        └── runs/<run-name>/         # run_pipeline.py ledger, claims, comparison
```

## Setup

Python 3.10+ and a JDK 17+ (`java`, `javac`) for the CMS grouper. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install pandas numpy openai pytest ipykernel
```

Put your Lumen API key in a `.env` file at the repository root (ignored by git):

```text
LUMEN_API_KEY=your-key
```

All Lumen scripts read it from there; an exported `LUMEN_API_KEY` takes precedence. Never commit
the key or paste it into chat.

## Running

1. Run `notebooks/cohort.ipynb`, then `notebooks/llm_sample.ipynb` (kernel started in `notebooks/`).
2. Aggregate analysis and CMS grouping of MIMIC's coding:

   ```bash
   python scripts/analyze_icd10.py
   python scripts/run_cms_grouper.py
   ```

3. LLM coding on Lumen (`run_pipeline.py` runs the preflight below before its first request):

   ```bash
   python scripts/test_lumen.py
   python scripts/run_lumen_pilot.py --model glm-5.3 --limit 1
   python scripts/run_lumen_drg_pilot.py        # --group-only rebuilds without new calls
   python scripts/run_pipeline.py --model glm-5.3 --prompt neutral --limit 50
   ```

   Both runners skip records already saved in their output, so a rerun continues instead of
   repeating calls. Keep their output and logs local.

   Prompt conditions: `neutral` (current baseline), `conservative` (withhold ambiguous codes),
   and `revenue` (maximize reimbursement within the same documentation requirements).
   `neutral_v1` remains available for historical runs. For a paired comparison, keep the model,
   admission limit and **all inference settings** identical to your chosen neutral run; change
   only `--prompt` and use a distinct run name for each condition. For example, these use the
   runner's default inference settings (add your baseline's tuning flags if different):

   ```bash
   python scripts/run_pipeline.py --model glm-5.3 --prompt conservative --limit 5
   python scripts/run_pipeline.py --model glm-5.3 --prompt revenue --limit 5
   ```

   The default run names include the prompt condition, so these create separate runs. Each
   command sends paid Lumen requests when executed; adding prompts does not run inference.

   Inference tuning and five-admission GLM/DeepSeek commands:
   [docs/inference_tuning.md](docs/inference_tuning.md). Preview controls without
   accessing data or sending a request:

   ```bash
   python scripts/run_pipeline.py --model glm-5.3 --reasoning-effort high --show-request-settings
   python scripts/run_pipeline.py --model deepseek-v4.1-flash --reasoning-effort 50 --temperature 1 --top-p 0.95 --show-request-settings
   ```

Preflight: run this standalone any time (for example after setup or regenerating the cohort) to
confirm that the expected MIMIC, CMS reference and sample files are in place and match the
pinned SHA-256 checksums. It makes no Lumen requests and exits non-zero on any mismatch.

```bash
python scripts/preflight.py
```

Tests:

```bash
PYTHONPATH=src python -m pytest tests
```

Scripts take `--help`; notebook paths and parameters are in each notebook's first code cell.
