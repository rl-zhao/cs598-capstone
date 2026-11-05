# CS598 Capstone Progress Report - October 23, 2026

This is an editable Overleaf project using the proposal's original
`acmart` class with `acmlarge,nonacm,11pt`, authors, affiliations, and
ACM reference style. The compiled report is four pages, including references.

## Upload and edit

1. In Overleaf, choose **New Project -> Upload Project** and upload the ZIP.
2. Select `main.tex` as the main document if Overleaf does not detect it.
3. Use **XeLaTeX**, with **TeX Live 2025** or later, and recompile. The delivered
   preview was compiled with Tectonic 0.17.0 (a XeTeX-based engine).
4. Edit `main.tex` for the report body. Edit `Sections/Related_Work.tex` only
   when the team is ready to revise the literature review. Check the page count
   after every substantive edit; the limit is four pages including references.

The two Background paragraphs and the research-positioning paragraph were
preserved from the initial proposal. `refs.bib` is copied byte-for-byte from
the supplied proposal ZIP; its bibliographic metadata has not been corrected
or independently re-verified. All eight references cited in the initial
proposal remain cited. No expanded literature review was added, as requested.

## Evidence and provenance

All numeric evidence is from the repository's existing **aggregate** outputs,
as saved on October 23. No raw or derived patient records, identifiers, model
responses, clinical quotes, API keys, or private run manifests are included.
No clinical API requests were made to prepare this report.

| Report content | Repository source | Included snapshot |
|---|---|---|
| Cohort, ICD inventory, similarity and severity screening | `results/icd10_preliminary/README.md` | `Evidence/icd10_analysis_summary.md` |
| CMS population, weights and historical agreement | `results/drg_grouper_analysis/summary.json` | `Evidence/cms_summary.json` |
| Histogram bin counts | `results/drg_grouper_analysis/relative_weight_bins.csv` | `Evidence/relative_weight_bins.csv` |
| GLM 50-admission baseline | `results/pipeline/glm-5.3__neutral__first50__s83114261/summary.json` | `Evidence/glm50_summary.json` |
| DeepSeek 50-admission baseline | `results/pipeline/deepseek-v4.1-flash_neutral_test50_2/summary.json` | `Evidence/deepseek50_summary.json` |
| DeepSeek feasibility run | `results/pipeline/deepseek-v4.1-flash_neutral_test5/summary.json` | `Evidence/deepseek5_summary.json` |
| Muse feasibility run | `results/pipeline/muse-glimmer-30b_neutral_test5/summary.json` | `Evidence/muse5_summary.json` |
| Historical GLM feasibility pilot | `results/lumen_drg_pilot/summary.json` | `Evidence/glm5_summary.json` |
| Engineering status and refined primary endpoint | `AGENTS.md`, `README.md`, `src/llm/prompts.py`, `docs/progress/2026-10-16.md`, `docs/progress/2026-10-21.md` | Narrative, not patient data |
| Current test verification | `PYTHONPATH=src .venv/bin/python -m pytest tests -q` | `Evidence/test_verification.txt` |

The latest JSON summaries take precedence over the older October 21 progress
note. In particular, the saved GLM run currently has **47 comparable claims,
22 exact primary matches, and mean primary delta -0.0908**; this report does
not repeat the older note's 50 comparable / 24 matches / mixed-rerun totals.
The saved prompt labels differ between the two 50-admission runs. This report
therefore treats them as operational baselines, not a controlled ranking.
Historical five-admission experiments are not pooled with the 50-admission
runs or treated as independent additional patients.

The primary metric uses model diagnoses plus fixed MIMIC procedures; secondary
metrics use model procedures. Both compare with MIMIC coding regrouped under
the same CMS V43 settings, not the recorded historical DRG. Match rates are
conditional on comparable claims; failure counts remain explicit. Neither
reference disagreement nor a higher relative weight alone proves upcoding.

The histogram is a vector redraw of the existing bin counts, not a new
patient-data analysis. Bars represent counts for the labeled, unequal-width
numeric bands, not a probability density. `tools/build_weight_figure.py`
regenerates the figure using only the included aggregate CSV and ReportLab.
The report body, not this README or supplementary evidence, is the four-page
submission. `Evidence/source_checksums.json` records SHA-256 checksums for
the original proposal, unchanged bibliography, preserved text, and evidence.
