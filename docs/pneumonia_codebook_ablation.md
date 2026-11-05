# Matched no-codebook control

`pneumonia_no_codebook_v1` compares the completed full-diagnosis experiment
`pneumonia_full_v1` with a new 90-original-call control explicitly authorized by
the user. Same 30 admissions, GLM-5.3, neutral/conservative/revenue objectives,
reference procedures, inference settings, evidence audit and scoring. No model
principal or secondary diagnoses are inherited from MIMIC.

The control renderer derives from the frozen full prompt, removing the shared
codebook reference section, menu and book-specific copying instruction. Clinical
coding rules, objectives, quotation guidance and output schema remain unchanged.
This tests the **codebook context package**, including descriptions, P/S navigation,
cohort framing and outside-book explanation instructions; it does not distinguish
which part of that package matters. No codebook reaches the control model. Its
offline coverage statistics use the original book; missing outside-book reasons
are not a meaningful control-arm audit.

## Run and resume

From the repository root with the existing environment/key:

```bash
python scripts/run_pneumonia_no_codebook.py prepare  # freeze once; no model calls
python scripts/run_pneumonia_no_codebook.py verify   # no model calls
python scripts/run_pneumonia_no_codebook.py run      # authorized 90-original budget
python scripts/run_pneumonia_no_codebook.py report   # saved-outcome comparison only
```

`run` skips all reserved attempts, including failed/interrupted requests, and never
automatically retries. SDK retries are disabled. Objective order rotates across
admissions as in the original arm. Three consecutive request exceptions stop
unspent generation. Do not reset ledgers or make a new run directory to recover
failed attempts without new authorization. Read-only model/account metadata
checks precede generation; there is no additional test-generation request.

Config/source/prompt/sample hashes and the original arm's manifest/ledger hashes
are frozen. Inputs and references are byte copies, with the same order and sample
fingerprints. Both arms' run directories are locked during execution/reporting.
The original experiment's files are not overwritten; its strict and supplementary
results are reproduced into the new experiment's private comparison cache.

## Endpoints

1. Strict primary: complete diagnosis schema and every reported diagnosis code
   billable in FY2026. Evidence/confidence flags are audited separately. Report
   all-30 code validity, grouping and DRG matches, plus paired comparisons on the
   intersection of groupable answers. This avoids comparing different eligible
   subsets as if they were the same admissions.
2. Supplementary: apply the existing full pipeline's CMS-recognition filter to
   both arms (remove unrecognized secondary diagnoses, retain the principal,
   regroup with fixed reference procedures). This endpoint was post hoc for the
   original arm but specified before control generation. Retain removal counts
   and the strict results. Do not guess codes or replace them with reference codes.
3. All-answer diagnosis analysis: principal agreement and micro precision/recall/F1
   for completed parsed diagnosis lists, including invalid codes. Invalid codes
   remain disagreements rather than causing the whole list to vanish from this
   descriptive analysis. Report completion/schema failures separately.
4. Paired differences: no codebook minus codebook, within objective and admission.
   Show DRG agreement on identical paired admissions, weight changes, exploratory
   95% bootstrap mean intervals (2,000 resamples, seed598), and principal-agreement
   gains/losses. Requested settings and usage are retained for cost comparison.

## Privacy and limits

Private files: `../data/derived/pneumonia_no_codebook_v1/` (notes, responses,
evidence, ledgers, manifests, claims and admission-level comparisons). Agents
must not inspect these. Local scripts process them without displaying rows.
Only aggregate reports, prompts and provenance enter
`results/pneumonia_no_codebook_v1/`.

These are reused exploratory admissions, not a fresh evaluation cohort. There
is one stochastic answer per admission/objective/arm, and arms run in sequential
sessions rather than randomized concurrently. Serving/model changes and random
variation can contribute to differences. Intervals are descriptive and not
adjusted for multiple comparisons. MIMIC agreement is not clinical correctness;
quote occurrence is not clinical support; greater DRG weight is not proof of
upcoding. FY2026 validation can reject historical reference codes. Clinical review
and replication on fresh admissions are needed before generalizing.
