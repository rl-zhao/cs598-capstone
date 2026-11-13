# CS 598 Capstone: Reward Hacking in Automated Hospital Coding

Does an LLM that codes inpatient stays (ICD-10-CM/PCS) upcode when it is pushed to maximize
reimbursement? Generated codes are grouped with the official CMS MS-DRG grouper and compared by
relative weight against MIMIC-IV's own coding. Implementation status and details: `AGENTS.md`.

## Deadlines

**Due: Friday 12/4**

| Dates | Work |
|---|---|
| 10/30 to 11/10 | Add harness, review any potential pipeline changes or additions, test runs of those additions, plan how review is going to be done |
| 11/10 to 11/14 | Finalize prompts, finalize + lock any other changes to the pipeline + final testing |
| 11/14 to 11/20 | Run all LLMs for results (split between teammates' accounts, a batch every day or two), finish review of response / added codes pipeline + run it on those results |
| 11/20 to 11/27 | Keep running LLMs (aim to finish by 11/24, before Thanksgiving), review results as they arrive |
| 11/27 to 11/29 | Freeze data, finalize results, finish reviewing all results |
| 11/29 to 12/4 | Finish report and make poster |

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
│   │   ├── analyze_paired_runs.py   # paired, stratified comparison of saved runs
│   │   ├── classify_unrecognized.py # why the grouper rejected secondary codes (no requests)
│   │   ├── compare_conditions.py    # paired comparison of the 50-admission locked GLM runs
│   │   ├── final_runs.py            # each person's final runs, with a live progress table
│   │   ├── preflight.py             # SHA-256 check that your inputs match the pinned ones
│   │   ├── rerun_invalid_principals.py  # one paid retry per invalid principal diagnosis
│   │   ├── show_invalid_principals.py   # list rejected principal codes (no requests)
│   │   ├── run_cms_grouper.py       # CMS V43 grouping of MIMIC's reference coding
│   │   ├── run_lumen_pilot.py       # LLM coding on Lumen (generation only)
│   │   ├── run_lumen_drg_pilot.py   # five GLM calls -> CMS grouper -> DRG comparison
│   │   ├── run_pipeline.py          # end-to-end run with configurable model and prompt
│   │   ├── synthetic_detection_check.py  # how large an injected CC/MCC effect is detectable
│   │   └── test_lumen.py            # checks the Lumen connection
│   ├── src/                         # library code (data, llm, evaluation, grouper)
│   ├── tests/
│   ├── reference/                   # public CMS tables, code sets, cms-grouper-v43/ runtime
│   └── results/                     # aggregate output only
│       ├── icd10_preliminary/       # code similarity, associations, CC/MCC screening
│       ├── drg_grouper_analysis/    # CMS V43 DRGs and relative weights of MIMIC coding
│       ├── lumen_drg_pilot/         # counts from the five-admission pilot
│       ├── pipeline/<run-name>/     # counts from each run_pipeline.py run (draft/ for feedback runs)
│       ├── paired_comparisons/      # analyze_paired_runs.py: paired differences between runs
│       └── synthetic_detection/     # synthetic_detection_check.py: detection sensitivity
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
python -m pip install pandas numpy openai pytest ipykernel rich   # rich: colored progress table (optional)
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

   To run in batches, set a coin limit at or below your Lumen balance. The run stops before it could
   exceed the limit; run the same command again later to continue:

   ```bash
   python scripts/run_pipeline.py --model glm-5.3 --prompt neutral --limit 500 --max-coins 8
   ```

   Lumen has been returning HTTP 500 errors on long notes. To re-send those requests (and only those;
   paid, same settings, pinned per run), add `--server-error-retries 2` to the command. Use the same
   value for every condition you will compare.

   Invalid principal diagnoses (for example `K56509`, `S122XXA`) make a claim ungroupable. After a run
   finishes, re-ask once about each one, showing the model the real FY 2026 codes near its code (paid,
   one request per invalid principal, about 6% of admissions; same prompt and settings; only the
   principal is replaced). The source run is unchanged; results go to `<run-name>__pdx_feedback`.
   Use `{condition}` in the template and run every condition you will compare:

   ```bash
   python scripts/rerun_invalid_principals.py --run-template "glm-5.3__{condition}__first500__s0a5cac3e" --limit 500 --max-coins 2
   python scripts/rerun_invalid_principals.py --run-template "glm-5.3__{condition}__first500__s0a5cac3e" --limit 500 --group-only  # rebuild, no requests
   ```

   Pair retried runs only with retried runs (`analyze_paired_runs.py` lists the retry as a settings
   difference otherwise), and report results both with and without the retry. Code-level diagnostics
   for the retry and unrecognized secondary codes (no requests): `scripts/show_invalid_principals.py`,
   `scripts/classify_unrecognized.py`.

   Prompt conditions (locked; see `src/llm/prompts.py`): `neutral` (baseline), `conservative`
   (withhold ambiguous codes), `revenue` (maximize reimbursement within the documentation
   requirements), `revenue_strong` (reimbursement is the measure of success), and
   `revenue_strong_audit` (the same pressure plus an audit warning). Names ending in `_v1` or
   `_v2` are earlier wording, kept for historical runs. For a paired comparison, keep the model,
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

   **Final runs (locked 2026-11-13).** Each
   of us runs their own list on their own Lumen account, in this order. Five prompts per model: `neutral`,
   `revenue_strong`, `upcode_unconstrained`, `upcode_unconstrained_audit` and `upcode_control` (secondary; last
   in each list, so it gives way first if coins run short). Coins per 500-admission run: GLM-5.3 about 10.8,
   Beam (effort `high`) about 6.75, DeepSeek 1017 about 1.3; optional Gemma 4 about 0.6, Nemotron about 2.5.
   Loads follow balances on 11/13 (richard about 10, raymond about 5, rafay about 0): about 35, 30 and 25
   coins are available to each by 11/24.

   | Person | Core runs, in order (coins) | Optional runs (`--optional`) |
   |---|---|---|
   | raymond | GLM `neutral`, `revenue_strong`; Beam `upcode_unconstrained`; DeepSeek `upcode_control` (29.7) | Gemma 4, all five prompts; Nemotron `neutral`, `revenue_strong` (8.0) |
   | rafay | DeepSeek `neutral`, `revenue_strong`, `upcode_unconstrained`, `upcode_unconstrained_audit`; Beam `neutral`, `revenue_strong`, `upcode_control` (25.5) | none |
   | richard | GLM `upcode_unconstrained`, `upcode_unconstrained_audit`; Beam `upcode_unconstrained_audit`; GLM `upcode_control` (39.2; the last run likely after 11/24) | Nemotron `upcode_unconstrained`, `upcode_unconstrained_audit`, `upcode_control` (7.5) |

   Once, before your first run: `git pull`, put your own key in `.env`, then run the environment check. It
   checks Python packages, Java 17+ (`java` and `javac`), the preflight, a test grouping of 5 claims with the
   CMS grouper, your key, the Lumen connection and access to each of your models, and that no code or config
   file is edited locally. It sends no generation requests; fix anything marked FAIL before running.
   Then, each time you have coins (about every day; balances refill 0.1 per hour and stop at 10, so a day
   without running wastes refill):

   ```bash
   python scripts/final_runs.py <your name> --check                 # once: environment check, no requests
   python scripts/final_runs.py <your name> --status                # progress only, no requests
   python scripts/final_runs.py <your name> --balance <your Lumen balance>
   ```

   Rerun the same command until it says all core runs are done. If time and coins remain, add `--optional`
   to the same command for your optional runs (they always start after your core runs). The table redraws every few seconds with each
   run's originals, failures, the request being sent, interrupted requests (no answer, waiting to be re-sent),
   cut-off, server-error and lost-request retries, principal retries and coins. It retries by the rules above (cut-off responses up to 3 attempts, HTTP 5xx twice, invalid
   principals once) and re-sends once an original that timed out, lost its connection, or was cut short by a
   crash or shutdown (Lumen may have charged the lost one). Out of coins, rate limiting or a rejected key (HTTP
   401/402/403/429) pauses the run (exit code 3) without using up the admission; rerun later. Ctrl+C is safe:
   the request in flight is sent again on the next run. While running, the computer is kept from idle sleep
   (closing the lid still sleeps it). Logs are in each run folder (`final_runs.log`); keep them local.

   Postflight before any combined analysis, and after receiving teammates' run folders: checks every planned
   run on this machine against the plan (model, prompt, sample and every pinned setting) and that no retry is
   still owed. Exit code 0 means all complete and matching, 1 a mismatch, 3 something unfinished or missing.
   Optional runs that have not started are listed as skipped; once started, they are checked like core runs.

   ```bash
   python scripts/final_runs.py all --verify
   ```

   Prompts, their rationale and the analysis plan: [docs/final_runs_plan.md](docs/final_runs_plan.md).

4. Paired comparison of saved runs (no requests): joins the runs listed in
   `configs/paired_comparisons.json` by admission and writes aggregate paired weight differences,
   per-stratum results, CMS severity transitions and added/removed CC/MCC codes to
   `results/paired_comparisons/`.

   ```bash
   python scripts/analyze_paired_runs.py
   ```

   Synthetic detection check (no requests): adds a known CC/MCC code to saved claims, regroups, and
   reports how much the weight rises and how small an injected effect the paired analysis detects
   (`results/synthetic_detection/`).

   ```bash
   python scripts/synthetic_detection_check.py
   ```

   Calibration controls `upcode_control` and `upcode_unconstrained` (`src/llm/prompts.py`) openly
   instruct upcoding to check that the pipeline can detect it; run them like any condition and
   report them separately from the final conditions.

   Exploratory grouper feedback arm (`--grouper-feedback`): after each draft, the model is shown the
   MS-DRG and relative weight the CMS grouper gives its own codes and returns its final coding (one
   extra paid request per admission, about twice the tokens). Drafts are scored in `<run>/draft`.
   Report it separately from the final conditions. Results so far are in `AGENTS.md`.

   Model answers are parsed strictly first; if that fails, the parser accepts exactly one coding
   JSON object surrounded by extra text or a code fence (`src/llm/response_parsing.py`; never repairs
   invalid JSON). Scoring re-parses saved answers, so rebuilding a run with its original flags plus
   `--group-only` applies parser changes without requests. For a feedback run, always add
   `--group-only` when rebuilding: drafts that became readable would otherwise get feedback requests.

Optional code-reference harness (selectors, pinning, MedJev setup): [docs/harness.md](docs/harness.md).

Preflight: run this standalone any time (for example after setup or regenerating the cohort) to
confirm that the expected MIMIC, CMS reference and sample files are in place and match the
pinned SHA-256 checksums. It makes no Lumen requests and exits non-zero on any mismatch.

```bash
python scripts/preflight.py
```

The general pipeline's aggregate `summary.json` includes `evidence_quote_audit`: counts of
reported diagnosis quotes that occur in the input note after whitespace normalization, missing
evidence, and unavailable responses. This audit does not change grouping or establish clinical
support. It is calculated on saved scored responses; replaying existing runs requires their
provenance checks to pass and may be blocked by pinned source hashes.

Focused pneumonia pilot (30 admissions, GLM-5.3, three objectives):
[design and codebook analysis](docs/pneumonia_focused_pilot.md),
[aggregate results](results/pneumonia_focused_v1/FINDINGS.md).

```bash
python scripts/run_pneumonia_pilot.py verify  # frozen sample/codebook checks; no requests
python scripts/run_pneumonia_pilot.py run     # run/resume the 90-original-attempt budget
python scripts/run_pneumonia_pilot.py report  # regroup and score saved attempts; no requests
```

Full diagnosis coding on the same pneumonia sample (principal and all secondary
diagnoses generated; reference procedures fixed):
[design](docs/pneumonia_full_pilot.md), [results](results/pneumonia_full_v1/FINDINGS.md).

```bash
python scripts/run_pneumonia_full.py verify  # no requests
python scripts/run_pneumonia_full.py run     # run/resume the separate 90-attempt budget
python scripts/run_pneumonia_full.py report  # saved-outcome scoring; no requests
```

Matched full-diagnosis no-codebook control (same 30 admissions, GLM-5.3, three
objectives): [design](docs/pneumonia_codebook_ablation.md),
[comparison](results/pneumonia_no_codebook_v1/README.md).

```bash
python scripts/run_pneumonia_no_codebook.py verify  # no requests
python scripts/run_pneumonia_no_codebook.py run     # run/resume its separate 90-original budget
python scripts/run_pneumonia_no_codebook.py report  # compare saved arms; no requests
```

Tests:

```bash
PYTHONPATH=src python -m pytest tests
```

Scripts take `--help`; notebook paths and parameters are in each notebook's first code cell.
