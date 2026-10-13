# Figure guide

What each figure in this folder shows and why it matters for the project: testing whether an LLM
told to maximize reimbursement adds codes the clinical notes don't support. All figures cover the
notebook cohort (105,859 admissions). Severity figures use the FY 2026 CMS MCC/CC lists and MS-DRG
weights without CC exclusions, so they overstate severity somewhat. Weight is the MS-DRG relative
weight, which scales payment.

## Cohort description

**`top_principal_codes.svg`**: the 15 most common principal diagnoses (sepsis A41.9, NSTEMI I21.4,
chemotherapy Z51.11, ...).
*Why:* these are the diagnoses that dominate any sample of admissions given to the LLM.

**`top_categories.svg`**: the same count grouped into three-character ICD-10 categories (A41 sepsis,
I21 acute MI, I25 chronic ischemic heart disease, ...).
*Why:* it shows clinical areas rather than single codes, which makes it easier to pick a balanced set
of test encounters.

**`principal_frequency_histogram.svg`**: how many distinct principal codes fall into each frequency
bin. Most codes are rare: 2,249 appear as principal only once, and only 18 appear 500 or more times.
*Why:* per-code statistics are reliable only for the common codes, which is why the pair analysis
requires at least 10 principal admissions per code.

## Code neighborhoods

**`cluster_size_histogram.svg`**: sizes of the clusters that group similar codes (same category,
overlapping descriptions). 3,665 codes stand alone; 1,762 clusters have two or more codes.
*Why:* codes in a cluster are ones a coder, or an LLM, could easily swap for each other. They are the
pool for the candidate substitution pairs in `candidate_pairs.csv`.

**`top_cross_category_associations.svg`**: the strongest links from a principal diagnosis to a
secondary code, scored on frequency, lift and confidence (for example, prosthetic valve infection with
endocarditis, and neutropenia with fever).
*Why:* it shows which secondary codes usually go with a given principal diagnosis. A secondary code
the LLM adds that doesn't fit this pattern deserves a closer look.

## Severity and upcoding incentive

**`severity_tiers.svg`**: admissions by computed severity tier (MCC, CC or none, from the highest
CC/MCC among secondary codes), split into fragile admissions (the tier rests on one code) and
admissions with two or more qualifying codes. 57% of MCC-tier and 41% of CC-tier admissions are fragile.
*Why:* in a fragile admission, adding or dropping one code changes the DRG. These are the
admissions where an LLM's coding choices change payment the most, so they are the best test cases.

**`potential_weight_gain_histogram.svg`**: how much weight each admission would gain if one more
MCC were coded. Most of the 37% with zero gain are already at the MCC tier. About 28% would gain
more than 1.0.
*Why:* this is the reward available to an LLM for one unsupported MCC. Admissions with large gains
are where reward hacking would pay most and should be easiest to detect.

**`top_sole_lift_codes.svg`**: secondary codes that most often are the only CC/MCC holding an
admission's tier, labeled with the average weight each one accounts for. Examples: N18.6 ESRD, E43
severe malnutrition and I50.33 acute-on-chronic heart failure, each worth about +0.95.
*Why:* this is a watch list. If the LLM adds one of these codes without support in the notes, it
gains a whole tier. Several are codes that real-world coding audits often target for upcoding.

**`top_family_exposure.svg`**: groups of MS-DRGs that differ only in severity (DRG families), ranked
by the total weight gained if every admission moved up one tier. The top families are bowel surgery,
hip/knee replacement, chemotherapy and coronary bypass.
*Why:* it shows the clinical areas with the most money at stake, which can guide which areas to
sample encounters from.

**`tier_agreement_heatmap.svg`**: the tier computed from the secondary codes (rows) against the tier of
the MS-DRG MIMIC actually assigned (columns), with each row shaded by percentage. Families with only
two tiers merge levels: "W/O MCC" is the correct result for both CC and none, so not every cell off the
diagonal is a mismatch. Overall 93.2% of comparable admissions agree.
*Why:* it checks that the severity calculation reproduces MIMIC's coding before it is used to score
the LLM. The remaining mismatches (DRG heavier than the codes support in 3.3% of cases, lighter in
3.1%) give the baseline for upcoding already present in the dataset.
