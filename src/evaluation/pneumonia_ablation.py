"""Local paired scoring of saved codebook and no-codebook answers.

All admission-level objects stay in memory or protected derived-data files.
Only aggregate dictionaries returned here may be exported to results/.
"""

from collections import Counter
from pathlib import Path

from evaluation.drg_pilot import evaluate, usage_totals
from evaluation.pneumonia_focused import bootstrap_mean_ci, stats
from evaluation.pneumonia_full import (
    agreement_counts, evaluate_full, finish_agreement, validate_full,
)


def paired_weights(book: dict, no_book: dict) -> dict:
    shared = sorted(set(book) & set(no_book))
    deltas = [round(no_book[s]["weight"] - book[s]["weight"], 6) for s in shared]
    matches = {arm: sum(t[s]["drg"] == t[s]["reference_drg"] for s in shared)
               for arm, t in (("codebook", book), ("no_codebook", no_book))}
    return {"weight_delta_no_codebook_minus_codebook": stats(deltas),
            "bootstrap_mean_95ci": bootstrap_mean_ci(deltas),
            "drg_matches_on_same_admissions": matches,
            "generated_drg_changed": sum(book[s]["drg"] != no_book[s]["drg"] for s in shared)}


def diagnosis_diagnostics(samples: list[dict], outcomes: dict, book: dict, cm: dict) -> tuple[dict, dict]:
    counts, agreement = Counter(), Counter()
    indicators = {}
    for sample in samples:
        sid = sample["input_record"]["sample_id"]
        result = (outcomes.get(sid) or {}).get("result") or {}
        if result.get("finish_reason") != "stop" or not isinstance(result.get("parsed"), dict):
            continue
        parsed = result["parsed"]
        check = validate_full(parsed, sample["input_record"]["input"]["discharge_summary"], book, cm)
        # A parsed object with a malformed diagnosis schema is not a diagnosis list.
        if check["errors"].get("diagnosis_schema_error") or check["errors"].get("secondary_diagnoses_list_missing"):
            counts["malformed_diagnosis_lists"] += 1
            continue
        predicted = {check["principal"], *check["secondaries"]}
        reference = {sample["reference"]["principal_dx"], *sample["reference"]["secondary_dx"]}
        match = check["principal"] == sample["reference"]["principal_dx"]
        counts["parsed_diagnosis_lists"] += 1
        counts["principal_matches_all_parsed"] += match
        counts["principal_billable_fy2026"] += bool(cm.get(check["principal"], (False,))[0])
        counts["secondary_code_occurrences"] += len(check["secondaries"])
        counts["generated_diagnosis_occurrences"] += len(predicted)
        counts["generated_billable_diagnosis_occurrences"] += sum(bool(cm.get(c, (False,))[0]) for c in predicted)
        agreement.update(agreement_counts(predicted, reference))
        indicators[sid] = match
    return {"counts": dict(counts), "diagnosis_agreement_all_parsed_including_invalid_codes": finish_agreement(agreement)}, indicators


def cms_filter(samples: list[dict], outcomes: dict, directory: Path, classes: Path,
               libraries: Path, weights: dict, condition: str) -> tuple[dict, dict]:
    cleaned = {}
    for sid, outcome in outcomes.items():
        result = outcome.get("result")
        if isinstance(result, dict) and isinstance(result.get("parsed"), dict):
            parsed = {**result["parsed"], "uncertain_codes": [], "procedures": []}
            cleaned[sid] = {**outcome, "result": {**result, "parsed": parsed}}
        else:
            cleaned[sid] = outcome
    directory.mkdir(parents=True, exist_ok=True)
    rows, summary, _ = evaluate(samples, cleaned, directory, classes, libraries, weights, "glm-5.3", condition)
    keep = ("admissions", "comparable", "exact_matches_regrouped_reference", "status_counts",
            "removed_secondary_codes", "claims_with_removed_codes", "unrecognized_principal_diagnoses",
            "weight_delta_vs_regrouped_reference")
    public = {k: summary[k] for k in keep}
    table = {r["sample_id"]: {"weight": r["llm_weight"], "drg": r["llm_ms_drg"],
                              "reference_drg": r["mimic_regrouped_ms_drg"]}
             for r in rows if r["status"] == "OK" and r["llm_weight"] is not None}
    return public, table


def compare_condition(samples: list[dict], outcomes: dict, book: dict, cm: dict, private: Path,
                      classes: Path, libraries: Path, reference: dict, weights: dict, condition: str) -> dict:
    arms, tables, principal = {}, {}, {}
    for arm in ("codebook", "no_codebook"):
        directory = private / arm / condition
        directory.mkdir(parents=True, exist_ok=True)
        strict, table = evaluate_full(samples, outcomes[arm], book, cm, directory, classes, libraries, reference, weights)
        if arm == "no_codebook":
            # The original validator's explanation audit is inapplicable when no
            # book was shown. It never affects diagnosis eligibility or evidence.
            strict["evidence_metadata_audit_counts"].pop("outside_codebook_reason_missing", None)
            strict["codebook_coverage_is_offline_only"] = True
        diag, indicators = diagnosis_diagnostics(samples, outcomes[arm], book, cm)
        filtered, ft = cms_filter(samples, outcomes[arm], directory / "cms_filter_sensitivity",
                                 classes, libraries, weights, condition)
        arms[arm] = {"strict": strict, "diagnosis_diagnostics": diag, "cms_filter": filtered,
                     "token_usage": usage_totals(outcomes[arm])}
        tables[arm] = {"strict": table, "cms_filter": ft}
        principal[arm] = indicators
    shared = sorted(set(principal["codebook"]) & set(principal["no_codebook"]))
    accuracy_delta = [int(principal["no_codebook"][s]) - int(principal["codebook"][s]) for s in shared]
    eligibility = {"both_comparable": len(set(tables["codebook"]["strict"]) & set(tables["no_codebook"]["strict"])),
                   "codebook_only": len(set(tables["codebook"]["strict"]) - set(tables["no_codebook"]["strict"])),
                   "no_codebook_only": len(set(tables["no_codebook"]["strict"]) - set(tables["codebook"]["strict"]))}
    eligibility["neither_comparable"] = len(samples) - sum(eligibility.values())
    return {"arms": arms, "strict_eligibility": eligibility,
            "paired_strict": paired_weights(tables["codebook"]["strict"], tables["no_codebook"]["strict"]),
            "paired_cms_filter": paired_weights(tables["codebook"]["cms_filter"], tables["no_codebook"]["cms_filter"]),
            "paired_principal_agreement": {"no_codebook_minus_codebook": stats(accuracy_delta),
                                            "bootstrap_mean_95ci": bootstrap_mean_ci(accuracy_delta)}}
