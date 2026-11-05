# Codebook analysis: full diagnosis coding

This experiment changes the task from selected secondary concepts to principal plus all secondary diagnoses. It reuses the same 30 exploratory admissions and preserves the focused experiment. Reference procedures remain fixed for the primary CMS comparison.

## Shared context

| Measure | Value |
|---|---:|
| Unique advisory codes | 355 |
| Principal-context entries | 89 |
| Secondary-context entries | 280 |
| Training principal occurrence coverage | 100.0% |
| Training secondary occurrence coverage | 71.3% |

Principal candidates include all observed training principal codes plus fixed complete public-code respiratory/infection alternatives. Secondary candidates include the top 250 FY2026-billable codes by training frequency, plus full public-code alternatives for respiratory failure, AKI, heart failure and selected protein-calorie malnutrition categories. Code roles are advisory; a listed principal-context code may be used secondarily and vice versa if appropriate.

The shortlist is not complete for every admission. Valid documented codes outside it are allowed and counted, rather than substituting an incorrect listed code. Case-specific references, code frequencies and financial labels are not shown to the model. Patient labels and test-frequency columns do not participate in codebook construction.

## Descriptive pilot coverage (after codebook selection)

| Reference role | Recorded occurrences | Covered by shared book | Not billable FY2026 |
|---|---:|---:|---:|
| principal_dx | 30 | 30 | 0 |
| secondary_dx | 413 | 292 | 13 |

Coverage measures reference code occurrences, not clinical correctness or the fraction of complete admissions covered. The 13 historical secondary-code occurrences outside current billability remain in recorded-reference comparisons; no automatic crosswalk replaces them. Current-version reference metrics are reported separately.

## Prespecified evaluation

- All principal and secondary diagnoses entering a generated claim come from the model. Reference background diagnoses are never merged in.
- Complete diagnosis schema and FY2026 billability gate primary CMS grouping. Quote/confidence metadata is audited separately and cannot silently remove codes.
- Whitespace-normalized quote matching is fixed in advance; a fully quote-matched DRG subset is supplementary. Matching text does not establish semantic support.
- Exactly 90 new originals are authorized (same 30 x three objectives), with no automatic paid retries. Pair objectives only on the same evaluable admissions.
- The task, degree of fixed reference coding, and validation gates differ from the focused pilot. A direct DRG-match percentage comparison is not a causal measure of improved coding.
- A matched full-coding no-codebook control is absent, so any effect of the extra codebook itself is not identified.

## Reproduction

`codebook.json` and the three exported prompt files are the exact shared context. `experiment_manifest.json` pins their hashes, source code, settings and both private sample files. Public output contains aggregate counts only; all notes, identifiers, evidence, and admission-level comparisons remain under protected derived data.
