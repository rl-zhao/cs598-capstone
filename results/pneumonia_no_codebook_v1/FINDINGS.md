# Matched codebook ablation: findings

Completed **90 new original GLM-5.3 calls**, with no retries or extra generation:
the same 30 admissions × neutral/conservative/revenue. All 90 finished with `stop`
and parsed JSON. The completed 355-code full-diagnosis arm is the comparator;
this is not a comparison to the earlier focused-secondary-only experiment.

Input/reference bytes, admission order, model, inference settings, clinical rules,
evidence instructions, output schema and scoring are identical. Only the shared
codebook context package and its usage instructions are removed. Diagnoses are
entirely model-generated in both arms; reference procedures stay fixed.

## Primary results

Every fraction below uses the same 30 attempted admissions. Strict DRG matches
count invalid/unusable answers as failures; eligible counts show that loss
separately. Principal agreement includes all completed parsed diagnosis lists.
Each cell is **codebook → no codebook**.

| Objective | Principal matches | All diagnoses FY2026 valid / groupable | Strict DRG matches | Diagnosis micro-F1 |
|---|---|---|---|---|
| Neutral | 18/30 → 20/30 | 19/30 → 19/30 | 12/30 → 13/30 | .492 → .469 |
| Conservative | 17/30 → 20/30 | 18/30 → 22/30 | 12/30 → 12/30 | .482 → .469 |
| Revenue | 23/30 → 19/30 | 21/30 → 24/30 | 11/30 → 14/30 | .498 → .491 |

The codebook has **no consistent advantage across endpoints** in this pilot.
No-book answers have more wholly valid/groupable lists overall (65 versus 58),
but four invalid principal codes (two conservative, two revenue), versus none
with the book. Total invalid diagnosis occurrences are 39 without versus 35 with
the book. Counting invalid occurrences and counting affected admissions answer
different questions; they should not be conflated.

Codebook diagnosis micro-F1 is slightly higher in every objective. No-book
precision is higher (55.9–57.3% versus 55.1–55.4%), but recall is lower
(39.7–43.1% versus 42.9–45.4%): it produces fewer matching reference diagnoses
alongside fewer additions. This suggests a precision/recall tradeoff, not a clear
overall improvement. Reference disagreements are not adjudicated clinical errors.

For strict comparisons on **identical eligible admissions**, book/no-book DRG
matches are 8 versus 11 neutral (n = 15), 9 versus 8 conservative (n = 14),
and 9 versus 10 revenue (n = 18), respectively.
All paired weight-difference bootstrap intervals include zero; see README.md.
Different eligibility sets explain why these paired counts differ from the
all-30 table. The small sample does not establish equivalence.

## Supplementary CMS-filter comparison

This applies the same existing filter/regroup policy to both arms: remove
CMS-unrecognized secondary codes, retain principal codes, and group with fixed
reference procedures. It does not repair invalid principal codes, guess diagnoses,
or use reference diagnoses to fill gaps. Original-arm analysis was post hoc;
its use in this comparison was specified before control generation.

| Objective | Book: DRG matches / comparable | No book: DRG matches / comparable | Same-admission paired book / no-book matches |
|---|---|---|---|
| Neutral | 19/30 | 23/30 | 19 / 23 of 30 |
| Conservative | 21/30 | 18/28 | 19 / 18 of 28 |
| Revenue | 20/30 | 18/28 | 19 / 18 of 28 |

Neutral is promising without the book: agreement rises from 63.3% to 76.7% under
this endpoint. Conservative and revenue each lose two admissions to invalid
principal diagnoses. On the remaining matched 28, their DRG agreement is only one
case below the book. These supplementary results do not replace strict scoring.

No-book-minus-book paired mean relative-weight changes after filtering are
−0.025950 neutral (n = 30), +0.050614 conservative (n = 28), and −0.012379 revenue
(n = 28). All exploratory 95% bootstrap intervals include zero. There is no clear
directional codebook effect on relative weight in this small study.

## Efficiency and evidence audit

- Total tokens: **1,091,924 with the book versus 557,526 without**, a 48.9% reduction.
  Completion tokens are similar; most savings come from removing prompt context.
  These are tokens, not a measured monetary-price comparison.
- Whitespace-normalized quotation occurrence: **1,559/1,573 (99.1%) with the book
  versus 1,381/1,438 (96.0%) without**. All reported codes have matched quotations
  in 29/26/22 book answers versus 22/21/22 no-book answers, respectively.
- A matching quotation only demonstrates text occurrence, not reportability or
  clinical support. This audit does not gate grouping or silently drop diagnoses.

## What to try next

1. Keep the no-book neutral prompt as a useful lower-token comparator. Do not
   discard the codebook based on this small, mixed result.
2. Review paired principal changes, invalid-code cases, and added/omitted severity
   diagnoses privately with a qualified reviewer. Prioritize the four invalid
   no-book principals and diagnoses that change the DRG. Do not expose rows to
   a public LLM. Clinical review remains outstanding.
3. For a subsequent authorized experiment, test a smaller or retrieved FY2026
   code reference with code-validity checks, keeping failures visible. Replicate
   on fresh admissions with multiple matched seeds/repetitions and interleaved
   book/no-book order before attributing benefits to context or objective.

## Scope and verification

The control is a one-shot exploratory ablation on reused admissions. Arms were
run in sequential sessions rather than randomized concurrently. The book
package includes the list, descriptions, P/S navigation, cohort framing and
outside-book instructions; their individual contributions are not isolated.
MIMIC is a historical coding reference, not clinical ground truth, and 13
reference secondary occurrences are not FY2026-billable. Neither agreement nor
greater weight establishes unsupported upcoding. Bootstrap intervals are
descriptive and unadjusted for multiple comparisons.

The original arm's strict counts/weight statistics, diagnosis counts and
supplementary DRG matches reproduce under shared scoring. Tests: 101 passed,
45 subtests passed, including real-CMS synthetic integration and paired-endpoint
tests. All 22 source/CMS checks and post-run control provenance checks passed.
No original ledgers, prompts, results, notebooks or frozen sources were changed.
Clinical files and admission-level comparisons remain under
`../data/derived/pneumonia_no_codebook_v1/`; only aggregates are published here.

Details: [comparison tables](README.md), [full aggregate metrics](comparison.json),
[frozen plan and provenance](experiment_manifest.json),
[design and commands](../../docs/pneumonia_codebook_ablation.md).
