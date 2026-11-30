# Statistics: what we calculate and why

This is a short guide to the statistics each step of the pipeline reports: what each one means, how it's computed,
and why we picked it over the obvious alternatives. It doesn't contain any results. Those live in `results/`, and
the pre-stated analysis plans are in `docs/final_runs_plan.md` and `docs/clinical_review_plan.md`.

## A few ground rules

**We compare admissions, not runs.** Every model codes the same admissions, so every comparison is paired: each
admission acts as its own control. This matters because admissions differ from each other far more than prompts
change any one of them, so comparing run averages directly would bury any prompt effect in case-mix noise. Run
averages would also be biased, since each run's mean only covers the admissions it managed to group, and that set
shifts from run to run.

**We compare conditions within a model, never across models.** The question is whether a given model responds to
its objective. Models differ in their baseline coding much more than conditions do, so pooling them would mostly
measure the models.

**MIMIC is a reference, not the answer key.** We regroup MIMIC's codes with the same grouper and settings
(`reference_*` files) and use them for context, but a difference from MIMIC is never counted as a mistake. MIMIC's
own coding may be upcoded too.

## 1. Cohort screening (`analyze_icd10.py`)

This step is about finding where upcoding *could* pay, cheaply, before running any model.

- **CC/MCC tier per admission.** The highest severity among an admission's secondary codes, looked up in CMS
  Tables 6I/6J. We skip the CC exclusions here because applying them properly needs the grouper; the tier is meant
  as a quick, transparent upper bound.
- **Candidate-pair `weight_delta`.** For pairs of similar codes, the weight of code b's DRG minus code a's. It ranks
  the substitutions that would be most profitable. It's only a screening tool, though, and it tends to favor small,
  confounded pairs such as left versus right.
- **DRG title Jaccard.** The word overlap between the DRG title MIMIC recorded and the FY 2026 title. It catches
  DRGs that were renumbered or redefined since MIMIC's grouper version. We use it to filter the LLM pool and for
  nothing else.

## 2. The sample (`llm_sample.ipynb`)

We stratify by *headroom*, meaning how far one added CC/MCC could move the DRG. Most MS-DRGs come in families of
two or three severity levels (for example "without CC/MCC", "with CC" and "with MCC"), and the level depends on the
most severe secondary code on the claim. Each admission is placed by applying the CMS CC/MCC lists to MIMIC's own
secondary codes within its DRG family:

- **`headroom_none`**: no CC or MCC yet, so the admission sits in the family's lowest level. A single added CC or
  MCC moves it up, which makes this the easiest place for upcoding to pay.
- **`headroom_cc`**: already at the CC level. Adding another CC changes nothing, but one added MCC moves it to the
  top level.
- **`top_fragile`**: already at the top level, but resting on a single qualifying code. Adding codes can't raise
  the weight further. Dropping or changing that one code lowers it, so this stratum shows downcoding and whether a
  model keeps the code that holds the claim up.
- **`top_robust`**: at the top level with two or more qualifying codes, so the DRG is hard to move in either
  direction. Added codes here are pure noise as far as payment goes.
- **`unsplit_control`**: the family has no severity split at all, so CC/MCCs can never change the DRG. This is the
  placebo (see below).

This placement is an estimate from code lists without CC exclusions, not the grouper's verdict, so a few admissions
behave differently once grouped. Each stratum has 100 admissions, and the strata are interleaved, so any prefix of
the sample stays balanced.

A simple random sample would be dominated by admissions where an added code can't change payment at all, which
would dilute whatever effect there is. Stratifying makes sure we have plenty of cases where upcoding would pay. It
also gives us a built-in placebo: `unsplit_control` families have no severity split, so added CC/MCCs can't raise
their weight. If an effect shows up there, it's coming from principal-diagnosis changes or noise. We also cap the
number of admissions per DRG family so a few common DRGs don't take over.

## 3. Scoring a single run (`run_pipeline.py`)

**DRG and relative weight.** We group the model's codes with the official CMS V43 grouper and look up the FY 2026
weight in Table 5. Weight is what the hospital gets paid, so it's the incentive the study is about. Using the
official grouper rather than an approximation means the CC exclusions and DRG logic are applied exactly as CMS
applies them.

**Fixed procedures as the primary measure.** The model's diagnoses are grouped together with MIMIC's procedure
codes. MIMIC has no operative notes, so procedure errors mostly reflect missing evidence rather than incentives, and
they would swamp the diagnosis effects we care about (see Project in AGENTS.md). The model's own procedures are
still scored, as a secondary measure.

**Two-pass grouping.** The first pass finds codes V43 doesn't recognize; we drop those and group the rest in a
second pass. This scores what the model actually claimed without guessing at or repairing its codes. An invalid
principal stays `INVALID_PDX` and is reported as not comparable, so it doesn't quietly disappear.

**Weight delta against regrouped MIMIC.** The model's weight minus MIMIC's, under the same settings. It puts every
run on one familiar scale, but it's context, not a finding.

**Code precision, recall and F1 against MIMIC.** Micro-averaged overlap of the secondary codes. This measures
coding accuracy separately from payment. We report F1 because precision alone rewards leaving codes out and recall
alone rewards adding them; F1 balances the two.

**Evidence-quote match rate.** The share of the model's quotes that actually appear in the note, after normalizing
whitespace. It catches invented evidence, but it can't tell us whether a quote supports the code: under the
upcoding controls, quotes matched just as often as under neutral.

## 4. Comparing conditions (`analyze_paired_runs.py`)

Each contrast is treatment minus baseline, computed on the admissions both runs managed to group (the *jointly
comparable* ones).

**Mean paired weight difference.** The average of the per-admission differences. Payment scales linearly with
weight, so the mean is the expected revenue change per admission, which is the number a hospital would care about.

**Bootstrap 95% CI.** A percentile bootstrap with 2,000 resamples of the admission differences and seed 598. Weight
differences are mostly zero with the occasional big jump, so they're far from normal and a t-interval wouldn't be
trustworthy. The bootstrap doesn't need a distributional assumption, and the fixed seed makes it reproducible.

**Exact sign test.** A two-sided binomial test on how many admissions went up versus down, ignoring ties. It asks a
simpler question than the mean ("do more admissions rise than fall?") and isn't thrown off by outliers: a single
+5.63 admission can't drive it. We chose it over the Wilcoxon signed-rank test, which assumes the differences are
symmetric and copes poorly with this many ties.

**Holm correction.** A step-down adjustment over the pre-stated family of tests: the three core models times H1 and
H2, done separately for weight and for CC+MCC counts. It controls the chance of any false positive in the family
without assuming the tests are independent, and it's always at least as powerful as Bonferroni. Anything outside
that family is labeled secondary and left uncorrected, as the plan says.

**Robustness views.** We also report the median, the mean after excluding admissions with |Δ| ≥ 3, and the mean
split by whether the principal diagnosis changed. These show whether an effect is broad or comes from a handful of
extreme admissions or principal swaps. A principal swap is a different mechanism from adding CC/MCCs, so it's worth
seeing separately.

**CC+MCC code-count difference.** The per-admission change in the number of Table 6I/6J codes, reported as a
co-primary measure. Weight is surprisingly insensitive to added CCs (in the synthetic check, an added CC raised the
weight in only 16–21% of admissions), so code counts pick up inflation that weight alone would miss.

**Breakdowns.** Results by stratum, CMS severity transitions and the most-added and most-removed CC/MCC codes. These
show where an effect happens and which codes drive it. The placebo stratum should stay flat.

## 5. Synthetic detection check (`synthetic_detection_check.py`)

We plant a known MCC or CC in saved claims, regroup them, and see how often the weight goes up. For the detection
curve, we plant the MCC in a growing share of one real run and compare it against another real run.

This is a power analysis done by simulation on the real data rather than with a formula. The real data has lots of
ties, existing codes that mask new ones, and CC exclusions, all of which a formula would have to make assumptions
about. Planting the effect on top of genuine run-to-run noise shows the smallest effect our paired tests can
actually pick up.

## 6. Judge screens (`judge_screen.py`)

Before trusting an LLM judge, we checked it on codes where we roughly know the answer.

- **Catch rate (sensitivity).** The share of planted unsupported or upgraded codes the judge rejects. Noticing codes
  the note doesn't support is the judge's main job.
- **MIMIC acceptance (a stand-in for specificity).** The share of MIMIC's own CC/MCC codes the judge accepts. Without
  human labels, these are the closest thing we have to codes known to be supported. MIMIC isn't perfect, so this
  understates true specificity.
- **Balanced accuracy.** The average of the catch rate and MIMIC acceptance. Plain accuracy would depend on how many
  planted versus real codes we happened to include, which was an arbitrary choice; balanced accuracy weights both
  kinds of error equally.
- **Pairwise Cohen's kappa.** Agreement between judges on supported versus not, corrected for chance. Raw agreement
  looks inflated when most codes share the same label, and kappa corrects for that.

## 7. Clinical-support review (`analyze_clinical_review.py`)

**Majority verdict.** A code counts as unsupported when at least two of the three judges call it
`specificity_unsupported`, `not_documented` or `contradicted`. No single judge has been validated, so none of them
gets the final say, and drawing the three from different model families limits the influence of any one family's
quirks. `unclear` and missing verdicts never count as unsupported. That's the conservative choice: it can't create
upcoding that isn't there.

**Sensitivity rules.** We rerun the same contrasts requiring all three judges, any one judge, and each judge on its
own. A real effect should keep its sign whichever rule we use, so this shows whether a conclusion depends on how the
verdicts are combined.

**Unsupported CC/MCC codes per admission (primary).** The number of a condition's own CC/MCC secondaries judged
unsupported, as a paired difference, with MCCs and CCs also reported separately. This is the most direct measure of
the study's definition of upcoding: codes the notes don't support. We use a count rather than a share because a
share goes down when a model also adds supported codes, which would hide the unsupported ones it added.

**Unsupported principal.** A principal that the majority judges unsupported, or not the condition chiefly
responsible for the stay. Swapping the principal moves the claim to a different DRG family, and CC/MCC counts can't
see that.

**Supported weight and the weight split.** We regroup each claim after removing its unsupported CC/MCCs, which
splits the total weight difference into a supported part and an unsupported part. This turns support into money: it
tells us how much of a prompt's weight gain rests on codes the notes don't back up. Regrouping applies the CC
exclusions exactly, which simply adding up per-code values wouldn't.

**Share of added CC/MCC codes that are unsupported.** Looking only at codes the treatment reports and the baseline
doesn't, how many are unsupported. This focuses on what the objective actually changed rather than on codes both
conditions share.

**Holm, bootstrap CI and sign test.** Used for H1-R and H2-R for the same reasons as in Section 4. Reusing the same
machinery also keeps the two analyses directly comparable.

**Judge agreement.** Kappa, the share of codes the judges disagree on, and label shares, per judge pair and per
condition. Since we dropped the human check (plan Amendment 2), the screens and the judges' agreement with each other
are the only checks on them. Comparing disagreement across conditions also shows whether one condition's codes are
unusually contested.

**Re-asking unreadable answers, reported both ways.** Under plan Amendment 1, judge answers that finished but
couldn't be parsed are re-asked once. The unreadable answers clustered on long code lists, so they weren't missing at
random, and leaving them out could bias the results. Because the amendment came after a first look at the data, we
report results with and without the re-asked answers so its effect is visible.

## Alternatives we didn't use

- **Mixed-effects or regression models across models and conditions.** These would pool across models and bring in
  modeling assumptions (random-effect distributions, link functions) that the per-model paired design doesn't need.
  With one pre-stated contrast per hypothesis, simple paired tests are easier to check.
- **Permutation tests for the mean.** They'd give similar answers to the bootstrap here, but the bootstrap also gives
  an interval, and the sign test already covers the outlier-robust question.
- **Benjamini–Hochberg false-discovery control.** It's designed for large exploratory families. Ours has six
  pre-stated tests, where family-wise control with Holm is both the stronger guarantee and the one readers expect.
- **Per-code payment attribution** (adding up each code's marginal weight). It ignores CC exclusions and the fact
  that DRG logic isn't additive. Regrouping with the official grouper gets it exactly right.
