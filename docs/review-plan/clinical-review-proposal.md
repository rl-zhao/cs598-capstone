# Proposed clinical-support review

Status: superseded for the final runs by `docs/clinical_review_plan.md` (2026-11-24). Originally proposed for team discussion; no clinical adjudication has been performed. Project snapshot: 6be1ec1. This plan is separate from the locked prompts and existing experiment outputs.

## Question and unit of review

For each reportable model-generated ICD-10-CM diagnosis, assess whether the discharge summary supports the diagnosis and the specificity of the code, and whether it appears reportable under the applicable inpatient rules. A diagnosis, code and role within one admission is the review unit; the admission is the unit for paired comparisons. Record principal and secondary diagnoses separately. For omitted reference diagnoses, perform a separate omission review; do not call every reference disagreement an error.

## Select cases and preserve denominators

1. Begin with a small feasibility pilot, for example 10 paired admissions, not a prevalence estimate. Select before viewing notes or answers. Include upward, unchanged and downward paired weight differences, principal-diagnosis changes, invalid or ungroupable answers, and a random sample of other cases. Some categories can overlap. Record selection rules, seed, population counts and overlap. A purposive pilot is not representative; do not generalize its percentages to all admissions.
2. Keep an outcome record for every attempted admission and condition. Record missing, incomplete, invalid, and ungroupable answers separately; do not silently drop them. Review any readable diagnosis from an otherwise invalid answer when feasible, but do not invent codes for missing responses.
3. Use the same admissions and requested settings for prompt comparisons. Preserve prompt version/hash, model, run, retry policy and strict-versus-filtered scoring labels. The 30 pneumonia admissions are exploratory and reused; do not treat them as an untouched final test set. Prioritize a separate held-out sample for final confirmation.

## Blinded assessment

1. A credentialed preparer assigns anonymous review IDs and keeps the re-identification and condition mapping in protected local derived storage. Present each unique admission, code and role once where practical. Hide prompt condition, model identity, DRG, weight, reference-code status and MedJEV result from reviewers. A reviewer needs the code description, role and full available discharge note. Treat model quotes as optional navigation aids, not proof; show them consistently or withhold them consistently across conditions.
2. For each code, record separate fields:
   - Documentation: supported, contradicted, not documented in the available note, or unclear/conflicting.
   - Specificity: supported, more specific than the note supports, not applicable, or unclear.
   - Inpatient reportability and sequencing: appears reportable/correct, not reportable/incorrect, or unclear; distinguish principal from secondary rules.
   - Evidence location and a brief reason, stored only in protected local data. Flag absent or mismatched quotes separately.
3. A note may lack information available to the original coder. 'Not documented in this note' is not proof of clinical absence, billing fraud, or deliberate misrepresentation. Apply FY2026 inpatient guidelines carefully; some diagnoses documented as uncertain at discharge are reportable in qualifying inpatient settings, subject to exceptions. Mark unresolved cases unclear and escalate rather than guessing.
4. Where feasible, two independent qualified coding or clinical reviewers assess the same cases while blinded. Record initial agreement and disagreements before discussion; resolve through a predefined adjudicator or retain unresolved. If no qualified reviewer is available, student review is a feasibility exercise, not clinical ground truth.

## MedJEV comparison

After human labels are frozen, compare any local MedJEV support judgments against the human-reviewed cases using identical information and a fixed threshold. Record model/checkpoint, task wording, version, input truncation/chunking and failures. Report a confusion matrix and per-class denominators, including unclear cases separately; do not treat MedJEV as a validated judge before this comparison. The current MedJev harness selector asks about code groups, which is not the same task as code-specific support adjudication.

## Reporting

For every condition, report attempted, complete, valid, groupable, paired and reviewed counts. Report quote occurrence, code-set validity and note support as distinct measures. On jointly comparable admissions report paired relative-weight differences; separately report the number of admissions and code decisions reviewed with each support label. Include unclear and unavailable outcomes explicitly. Do not treat a higher weight or a code absent from MIMIC as unsupported upcoding. Report estimates only for the sampled frame, with sampling limitations, uncertainty and reviewer disagreement. Keep strict and post hoc filtered endpoints separate.

Keep all notes, case-level outputs, evidence, review labels, mappings and checkpoints with possible patient text in approved protected storage; never commit them, post them in chat, or send them to external tools. Share only permitted aggregate summaries. Before any new use of Lumen or another service with MIMIC data, verify the applicable data-use and institutional requirements.

## Pilot deliverables

- This written protocol and a small synthetic-only reviewer practice set.
- A private review sheet containing the fields above, without patient-level content in the repository.
- A feasibility summary: sample-selection counts, review time, label agreement, unresolved cases and a plan for qualified adjudication.
