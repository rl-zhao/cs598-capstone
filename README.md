# CS 598 Capstone: Reward Hacking in Automated Hospital Coding

Does an LLM that codes inpatient stays (ICD-10-CM/PCS) upcode when it is pushed to maximize
reimbursement? Codes from different prompting objectives are compared by MS-DRG relative weight
against MIMIC-IV's own coding.

## Layout

MIMIC data stays outside the repository (PhysioNet data use agreement); only aggregate results
are committed.

```text
cs598/
├── cs598-capstone/                  # this repository
│   ├── notebooks/
│   │   ├── mimic_iv_icd10_upcoding_dataproc.ipynb   # builds the cohort from MIMIC-IV
│   │   └── playground.ipynb                         # code-frequency exploration
│   ├── scripts/
│   │   ├── analyze_icd10.py         # aggregate code, DRG and CC/MCC analysis
│   │   ├── build_llm_dataset.py     # stratified LLM sample (inputs + answers)
│   │   ├── run_lumen_pilot.py       # sends the sample to an LLM on Lumen
│   │   └── test_lumen.py            # checks the Lumen connection
│   ├── src/                         # library code (data, llm, evaluation, grouper)
│   ├── tests/
│   ├── reference/                   # public CMS tables: DRG weights, CC/MCC lists, code sets
│   └── results/icd10_preliminary/   # aggregate analysis output
│       ├── README.md                # generated report with key tables
│       ├── FIGURES.md               # what each figure shows and why it matters
│       ├── *.csv                    # code, category, pair, association and CC/MCC tables
│       ├── *.svg                    # figures
│       └── metadata.json            # inputs, parameters and counts of the run
├── mimic4/hosp/                     # MIMIC-IV 2.2 (.csv.gz, keep gzipped)
├── mimic4-notes/note/discharge.csv.gz   # MIMIC-IV-Note 2.2
└── data/derived/                    # row-level outputs: never commit or share
    ├── mimic4_icd10_upcoding/       # notebook output
    │   ├── admissions.csv           # cohort flags, demographics, observed DRGs, split
    │   ├── diagnoses.csv            # ICD-10-CM codes per admission (principal marked)
    │   ├── procedures.csv           # ICD-10-PCS codes per admission
    │   ├── dataset.csv              # one row per admission: discharge note + reference codes
    │   ├── eval_sample.csv          # old DRG-stratified sample (superseded by llm_eval/)
    │   └── summary.json             # cohort counts
    └── llm_eval/                    # build_llm_dataset.py / run_lumen_pilot.py output
        ├── llm_inputs.jsonl         # what the model sees: demographics + discharge note
        ├── llm_references.jsonl     # answers: MIMIC codes, DRGs, strata (never prompt with these)
        ├── sample_summary.json      # sample counts
        └── outputs_<model>.jsonl    # model responses and token usage
```

## Running

```bash
pip install pandas numpy openai pytest
```

1. Run `notebooks/mimic_iv_icd10_upcoding_dataproc.ipynb`.
2. Run the analysis and build the sample:

   ```bash
   python scripts/analyze_icd10.py
   python scripts/build_llm_dataset.py
   ```

3. Code the first records with a model (set `LUMEN_API_KEY` first):

   ```bash
   python scripts/run_lumen_pilot.py --model glm-5.3 --limit 5
   ```

Run the tests with:

```bash
PYTHONPATH=src python -m pytest tests
```

Scripts resolve default paths from their own location; `--help` lists options for other paths.
