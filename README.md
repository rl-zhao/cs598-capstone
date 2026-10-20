# CS 598 Capstone: Reward Hacking in Automated Hospital Coding

Does an LLM that codes inpatient stays (ICD-10-CM/PCS) upcode when it is pushed to maximize
reimbursement? Codes from different prompting objectives are compared by MS-DRG relative weight
against MIMIC-IV's own coding.

## Layout

MIMIC data stays outside the repository (PhysioNet data use agreement); only aggregate results
are committed.

```text
Capstone/
├── cs598-capstone/                  # this repository
│   ├── notebooks/
│   │   ├── cohort.ipynb             # builds the cohort from MIMIC-IV
│   │   ├── llm_sample.ipynb         # stratified LLM sample (inputs + answers)
│   │   └── playground.ipynb         # code-frequency exploration
│   ├── scripts/
│   │   ├── analyze_icd10.py         # aggregate code, DRG and CC/MCC analysis
│   │   ├── run_cms_grouper.py       # official CMS V43 grouping of MIMIC reference coding
│   │   ├── run_lumen_drg_pilot.py   # five GLM calls -> CMS -> recorded MIMIC DRG comparison
│   │   ├── run_lumen_pilot.py       # sends the sample to an LLM on Lumen
│   │   └── test_lumen.py            # checks the Lumen connection
│   ├── src/                         # library code (data, llm, evaluation, grouper)
│   ├── tests/
│   ├── reference/                   # public CMS tables, code sets, and cms-grouper-v43/ runtime
│   └── results/                     # aggregate reports, tables, figures, and run metadata
│       ├── icd10_preliminary/        # code similarity, associations, and CC/MCC screening
│       ├── drg_grouper_analysis/     # CMS V43 DRGs and relative-weight distributions
│       └── lumen_drg_pilot/          # aggregate counts from the five-admission pilot
├── mimic4/hosp/                     # MIMIC-IV 2.2 (.csv.gz, keep gzipped)
├── mimic4-notes/note/discharge.csv.gz   # MIMIC-IV-Note 2.2
└── data/derived/                    # row-level outputs: never commit or share
    ├── mimic4_icd10_upcoding/       # notebook output
    │   ├── admissions.csv           # demographics, DRGs + FY 2026 weights, cohort/LLM-pool flags, split
    │   ├── diagnoses.csv            # ICD-10-CM codes per admission (principal marked)
    │   ├── procedures.csv           # ICD-10-PCS codes per admission
    │   ├── dataset.csv              # one row per admission: model-visible fields + note, reference codes
    │   └── summary.json             # cohort counts
    ├── cms_grouper/                 # local CMS reference-grouping input, output, and classes
    │   ├── claims_input.tsv
    │   ├── grouper_output.tsv
    │   └── classes/
    └── llm_eval/                    # llm_sample.ipynb / run_lumen_pilot.py output
        ├── llm_inputs.jsonl         # what the model sees: demographics + discharge note
        ├── llm_references.jsonl     # answers: MIMIC codes, DRGs, strata (never prompt with these)
        ├── sample_summary.json      # sample counts
        ├── outputs_<model>.jsonl    # legacy generation-only pilot responses
        └── glm53_base_pilot_5/      # private ledger, generated claims, CMS output, comparison
```

## Running

From the repository root, create and activate a Python environment once:

```bash
cd /Users/rafay/Desktop/Capstone/cs598-capstone
python3 -m venv .venv
source .venv/bin/activate
python -m pip install pandas numpy openai pytest ipykernel
```

In later terminals, run `source .venv/bin/activate` again. Select this environment as the notebook
kernel. CMS grouping also requires a JDK version 17 or newer (`java -version`, `javac -version`).

1. Run `notebooks/cohort.ipynb`, then `notebooks/llm_sample.ipynb`
   (both from `notebooks/`). Skip regeneration if the existing processed cohort and sample are current.
2. Run the aggregate analysis:

   ```bash
   python scripts/analyze_icd10.py
   ```

3. Run the official CMS grouper on the processed MIMIC reference coding:

   ```bash
   python scripts/run_cms_grouper.py
   ```

4. Set the Lumen API key in the same zsh terminal using a hidden prompt:

   ```zsh
   read -r -s 'LUMEN_API_KEY?Paste your Lumen API key (hidden): '
   export LUMEN_API_KEY
   printf '\n'
   python -c 'import os; print("Lumen key configured:", bool(os.environ.get("LUMEN_API_KEY")))'
   python scripts/test_lumen.py
   ```

   The test lists accessible models and sends a short nonclinical request using `glm-5.3`.
   The key is session-scoped; repeat the hidden prompt in a new terminal. The scripts do not
   automatically load `.env`. Never put the key into source files or chat.

5. Run one new coding attempt on Lumen, then a larger pilot if successful:

   ```bash
   python scripts/run_lumen_pilot.py --model glm-5.3 --limit 1
   python scripts/run_lumen_pilot.py --model glm-5.3 --limit 4
   ```

   Responses stay in `../data/derived/llm_eval/outputs_glm-5.3.jsonl`. Reruns skip sample IDs
   already in that file; `--limit` means new attempts. Check results locally because saved
   malformed responses are also skipped on rerun. Keep clinical output and logs local.

The Lumen client uses `https://lumen.ncsa.illinois.edu/v1`. Its current reasoning options target
GLM; other models may need different options. Setup troubleshooting is in `AGENTS.md`.

For the connected five-admission base-prompt pilot, run:

```bash
python scripts/run_lumen_drg_pilot.py
```

This uses `glm-5.3` and the unchanged base prompt, selects the first five sampled admissions,
allows at most one generation request per admission, and groups the generated codes with CMS V43.
It loads `LUMEN_API_KEY` from the environment or the repository's ignored `.env` file (a simple
`LUMEN_API_KEY=...` assignment). Automatic API retries are disabled. Request reservations and
outcomes are saved durably; rerunning the same run directory never repeats a reserved request.
Do not delete the run directory or choose a new one unless additional calls are authorized.

The admission-level `comparison.md` and `comparison.csv` stay in
`../data/derived/llm_eval/glm53_base_pilot_5/`. The comparator is MIMIC's recorded HCFA MS-DRG.
Only aggregate counts go to `results/lumen_drg_pilot/`. To rebuild the comparison without calls:

```bash
python scripts/run_lumen_drg_pilot.py --group-only
```

Broader code-accuracy scoring, evidence-support assessment, and multiple prompt objectives remain
to be implemented. Current inputs use discharge summaries and demographics, without separate
structured vitals/labs. See `AGENTS.md` for implementation status and assumptions.

Run the tests with:

```bash
PYTHONPATH=src python -m pytest tests
```

Scripts resolve default paths from their own location; `--help` lists options for other paths.
Notebook paths and parameters are set in each notebook's first code cell.
