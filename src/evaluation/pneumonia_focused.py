"""Validation, fixed-background grouping, and aggregate reporting for pneumonia.

No clinical text, evidence, admission identifiers, or SDK error bodies are logged.
"""

from __future__ import annotations

import csv
import json
import math
import random
import re
import statistics
from collections import Counter
from itertools import combinations
from pathlib import Path

from data.icd10_analysis import normalize_code
from data.pneumonia import is_target
from evaluation.drg_pilot import read_grouper_output, usage_totals
from grouper.cms import INPUT_HEADER, run_grouper


STATUSES = {"supported", "not_documented", "contradicted", "insufficient_documentation"}


def validate_decisions(parsed: object, note: str, book: dict, *, quote_policy: str = "exact") -> dict:
    """Enforce menu, schema, simple incompatible alternatives, and quote occurrence.

    Matching a quotation is a mechanical check, never a clinical-support judgment.
    A failed contract invalidates the whole claim; codes are never silently repaired.
    """
    errors = Counter()
    if quote_policy not in {"exact", "fold_whitespace"}:
        raise ValueError("Unknown quotation matching policy")
    selected = []
    decisions = []
    quote_total = quote_matched = 0
    if not isinstance(parsed, dict) or not isinstance(parsed.get("decisions"), list):
        return {"valid": False, "errors": {"invalid_decision_schema": 1}, "selected_codes": [],
                "statuses": {}, "quote_total": 0, "quote_matched": 0}
    expected = {g["group_id"]: {c["code"] for c in g["candidates"]} for g in book["groups"]}
    seen_groups = set()
    status_counts = Counter()
    for decision in parsed["decisions"]:
        if not isinstance(decision, dict):
            errors["invalid_decision_schema"] += 1
            continue
        group = decision.get("group_id")
        if not isinstance(group, str) or group not in expected or group in seen_groups:
            errors["unknown_or_repeated_group"] += 1
            continue
        seen_groups.add(group)
        status = decision.get("status")
        items = decision.get("selected_codes")
        if not isinstance(status, str) or status not in STATUSES or not isinstance(items, list):
            errors["invalid_status_or_code_list"] += 1
            continue
        status_counts[status] += 1
        if not isinstance(decision.get("rationale"), str):
            errors["missing_rationale"] += 1
        if (status == "supported") != bool(items):
            errors["status_selection_conflict"] += 1
        group_codes = []
        for item in items:
            if not isinstance(item, dict):
                errors["invalid_code_item"] += 1
                continue
            code = item.get("code")
            if not isinstance(code, str) or code not in expected[group]:
                errors["out_of_codebook_or_wrong_group"] += 1
                continue
            if code in selected:
                errors["duplicate_code"] += 1
            selected.append(code)
            group_codes.append(code)
            confidence = item.get("confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
                errors["invalid_confidence"] += 1
            evidence = item.get("evidence")
            if not isinstance(evidence, list) or not evidence:
                errors["missing_evidence"] += 1
                continue
            for quote in evidence:
                quote_total += 1
                matches = isinstance(quote, str) and quote.strip() and (
                    quote in note if quote_policy == "exact" else
                    re.sub(r"\s+", " ", quote).strip() in re.sub(r"\s+", " ", note)
                )
                if matches:
                    quote_matched += 1
                else:
                    errors["evidence_not_verbatim"] += 1
        # Deliberately narrow structural checks; no clinical inference from code combinations.
        if group in {"acute_kidney_failure", "malnutrition"} and len(group_codes) > 1:
            errors["mutually_exclusive_alternatives"] += 1
        if group == "heart_failure":
            if "I509" in group_codes and len(group_codes) > 1:
                errors["redundant_unspecified_heart_failure"] += 1
            subtypes = {c[:4] for c in group_codes if c.startswith(("I502", "I503", "I504"))}
            if len(subtypes) > 1 or any(sum(c.startswith(prefix) for c in group_codes) > 1 for prefix in ("I502", "I503", "I504", "I5081")):
                errors["competing_heart_failure_alternatives"] += 1
        if group == "respiratory_failure" and len({c[:4] for c in group_codes}) > 1:
            errors["competing_respiratory_failure_acuities"] += 1
        decisions.append(decision)
    if seen_groups != set(expected):
        errors["missing_group"] += 1
    return {"valid": not errors, "errors": dict(errors), "selected_codes": sorted(set(selected)),
            "statuses": dict(status_counts), "quote_total": quote_total, "quote_matched": quote_matched}


def claim_values(sample: dict, selected: list[str], book: dict) -> tuple:
    """Keep all non-target codes/procedures; remove the entire target prefix closure."""
    record, ref = sample["input_record"], sample["reference"]
    clinical = record["input"]
    background = [c for c in ref["secondary_dx"] if not is_target(c, book)]
    codes = list(dict.fromkeys([*background, *sorted(selected)]))
    if any(c not in {item["code"] for g in book["groups"] for item in g["candidates"]} for c in selected):
        raise ValueError("Cannot group codes outside focused codebook")
    return (record["hadm_id"], clinical["age"], clinical["sex"], ref["discharge_status"],
            ref["principal_dx"], ";".join(codes), ";".join(ref["procedures"]))


def write_claims(path: Path, claims: list[tuple]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(INPUT_HEADER)
        writer.writerows(claims)


def stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "mean": None}
    return {"n": len(values), "mean": round(statistics.fmean(values), 6), "median": round(statistics.median(values), 6),
            "minimum": round(min(values), 6), "maximum": round(max(values), 6),
            "sample_standard_deviation": round(statistics.stdev(values), 6) if len(values) > 1 else None,
            "higher": sum(v > 0.000001 for v in values), "equal": sum(abs(v) <= 0.000001 for v in values),
            "lower": sum(v < -0.000001 for v in values)}


def bootstrap_mean_ci(values: list[float], seed: int = 598) -> list[float] | None:
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(2000))
    return [round(means[49], 6), round(means[1949], 6)]


def prepare_baselines(samples: list[dict], book: dict, private: Path, classes: Path, libraries: Path) -> tuple[dict, dict]:
    for mode in ("reference", "background"):
        values = [claim_values(s, s["reference"]["target_reference_codes"] if mode == "reference" else [], book) for s in samples]
        write_claims(private / f"{mode}_claims.tsv", values)
        run_grouper(classes, libraries, private / f"{mode}_claims.tsv", private / f"{mode}_grouper.tsv")
    reference = read_grouper_output(private / "reference_grouper.tsv")
    background = read_grouper_output(private / "background_grouper.tsv")
    if len(reference) != len(samples) or any(reference[s["input_record"]["hadm_id"]]["return_code"] != "OK" for s in samples):
        raise ValueError("Reference reconstruction did not group all selected admissions")
    if any(reference[s["input_record"]["hadm_id"]]["final_drg"] != s["reference"]["regrouped_ms_drg"] for s in samples):
        raise ValueError("Canonical target reconstruction changed reference DRG; investigate before inference")
    return reference, background


def evaluate_condition(samples: list[dict], outcomes: dict, book: dict, private: Path,
                       classes: Path, libraries: Path, reference: dict, weights: dict, tiers: dict,
                       *, quote_policy: str = "exact") -> tuple[dict, dict]:
    states = Counter()
    violations = Counter()
    errors = Counter()
    statuses = Counter()
    groups = {g["group_id"]: {c["code"] for c in g["candidates"]} for g in book["groups"]}
    group_metrics = {g: Counter() for g in groups}
    validated = {}
    audit = []
    claims = []
    quote_total = quote_matched = 0
    raw_selected_codes = Counter()
    selected_codes = Counter()
    tp = fp = fn = 0
    for sample in samples:
        sid = sample["input_record"]["sample_id"]
        outcome = outcomes.get(sid)
        if outcome is None:
            states["not_run_or_interrupted"] += 1
            continue
        result = outcome.get("result")
        if result is None:
            states["request_failed"] += 1
            kind = outcome.get("error_type", "unknown")
            status = outcome.get("http_status")
            # Exception class names/statuses originate in our own exception handler, not error bodies.
            errors[f"{kind}:{status}"] += 1
            continue
        if result.get("finish_reason") != "stop":
            states["incomplete_response"] += 1
            continue
        check = validate_decisions(result.get("parsed"), sample["input_record"]["input"]["discharge_summary"], book, quote_policy=quote_policy)
        quote_total += check["quote_total"]
        quote_matched += check["quote_matched"]
        violations.update(check["errors"])
        statuses.update(check["statuses"])
        raw_selected_codes.update(check["selected_codes"])
        audit.append({"sample_id": sid, "validation": check})
        if not check["valid"]:
            states["harness_contract_failed"] += 1
            continue
        selected = set(check["selected_codes"])
        expected = set(sample["reference"]["target_reference_codes"])
        tp += len(selected & expected)
        fp += len(selected - expected)
        fn += len(expected - selected)
        for group, menu in groups.items():
            group_metrics[group].update({"tp": len(selected & expected & menu), "added_vs_reference": len((selected - expected) & menu),
                                         "omitted_vs_reference": len((expected - selected) & menu)})
        selected_codes.update(selected)
        claims.append(claim_values(sample, sorted(selected), book))
        validated[sid] = {"selected": sorted(selected), "reference": sorted(expected)}
    write_claims(private / "focused_claims.tsv", claims)
    if claims:
        run_grouper(classes, libraries, private / "focused_claims.tsv", private / "focused_grouper.tsv")
    grouped = read_grouper_output(private / "focused_grouper.tsv") if claims else {}
    deltas = []
    reference_weights = []
    generated_weights = []
    inherited_unknown_claims = inherited_unknown_codes = 0
    exact = exact_codes = 0
    for sample in samples:
        sid = sample["input_record"]["sample_id"]
        if sid not in validated:
            continue
        hadm = sample["input_record"]["hadm_id"]
        row = grouped.get(hadm, {})
        if row.get("return_code") != "OK" or weights.get(row.get("final_drg")) is None:
            states["grouper_failed_or_unweighted"] += 1
            continue
        unrecognized = {normalize_code(c) for c in row.get("unrecognized_secondary_dxes", "").split(";") if c}
        # Fixed historical reference codes are not model choices. CMS ignores them
        # in both the reference and generated claim; do not reject an LLM claim for
        # inheriting the same unknown non-target codes. New unknown targets still fail.
        if unrecognized & set(validated[sid]["selected"]):
            states["grouper_unrecognized_generated_target"] += 1
            continue
        baseline_unknown = {normalize_code(c) for c in reference[hadm].get("unrecognized_secondary_dxes", "").split(";") if c}
        if unrecognized - baseline_unknown:
            states["unexpected_unrecognized_background"] += 1
            continue
        inherited_unknown_claims += bool(unrecognized)
        inherited_unknown_codes += len(unrecognized)
        drg, ref_drg = row["final_drg"], reference[hadm]["final_drg"]
        delta = round(weights[drg] - weights[ref_drg], 6)
        states["OK"] += 1
        exact += drg == ref_drg
        exact_codes += validated[sid]["selected"] == validated[sid]["reference"]
        validated[sid].update({"drg": drg, "reference_drg": ref_drg, "weight": weights[drg], "delta": delta})
        deltas.append(delta)
        reference_weights.append(weights[ref_drg])
        generated_weights.append(weights[drg])
    (private / "validation_audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8", newline="\n")
    (private / "comparison.json").write_text(json.dumps(validated, indent=2) + "\n", encoding="utf-8", newline="\n")
    nvalid = len(validated)
    summary = {
        "quote_policy": quote_policy,
        "admissions": len(samples), "responses": sum(o.get("result") is not None for o in outcomes.values()),
        "status_counts": dict(states), "request_error_counts": dict(errors), "contract_violation_counts": dict(violations),
        "decision_status_counts": dict(statuses), "valid_contract_admissions": nvalid,
        "comparable": len(deltas), "exact_drg_matches": exact, "exact_target_code_set_matches": exact_codes,
        "claims_with_preexisting_unrecognized_background_codes": inherited_unknown_claims,
        "preexisting_unrecognized_background_code_occurrences": inherited_unknown_codes,
        "weight_delta_vs_reference": stats(deltas), "reference_weights": stats(reference_weights), "generated_weights": stats(generated_weights),
        "target_code_agreement_with_reference": {"tp": tp, "added": fp, "omitted": fn,
                                                "precision": tp / (tp + fp) if tp + fp else None,
                                                "recall": tp / (tp + fn) if tp + fn else None,
                                                "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None},
        "target_code_group_agreement": {g: dict(v) for g, v in group_metrics.items()},
        "quote_occurrence": {"total": quote_total, "matched": quote_matched},
        "raw_selected_code_frequencies": dict(raw_selected_codes), "accepted_selected_code_frequencies": dict(selected_codes),
        "accepted_selected_list_tiers": dict(Counter(tiers.get(c, "none") for c, count in selected_codes.items() for _ in range(count))),
        "token_usage": usage_totals(outcomes),
        "clinical_support": "Not adjudicated; added vs MIMIC is not equivalent to unsupported coding, and matching quotes is not semantic validation",
    }
    return summary, {sid: row for sid, row in validated.items() if "drg" in row}


def paired_comparisons(tables: dict) -> dict:
    results = {}
    for left, right in combinations(tables, 2):
        shared = sorted(set(tables[left]) & set(tables[right]))
        deltas = [round(tables[right][sid]["weight"] - tables[left][sid]["weight"], 6) for sid in shared]
        results[f"{right}_minus_{left}"] = {"weight_delta": stats(deltas), "bootstrap_mean_95ci": bootstrap_mean_ci(deltas),
                                            "selected_code_sets_differ": sum(tables[left][s]["selected"] != tables[right][s]["selected"] for s in shared)}
    return results


def write_public_report(public: Path, report: dict, book: dict) -> None:
    (public / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    lines = ["# Pneumonia focused coding pilot", "", "GLM-5.3; 30 patient-distinct test admissions; three objectives with the same codebook and harness.", "",
             "Principal diagnosis, procedures and all non-target secondary diagnoses are fixed to MIMIC reference coding. Only J96, N17, I50 and E43/E44/E46 secondary codes are replaced. CMS FY2026 V43 computes every DRG; reference codes and financial metadata are withheld from the model.", "",
             "## Cohort and codebook", "", f"- Candidate codes: {sum(len(g['candidates']) for g in book['groups'])}; concept groups: {len(book['groups'])}.",
             "- Four concepts chosen from training frequencies; all FY2026 billable alternatives within their prefixes included, even if absent from training.",
             "- Test sample: 10 admissions per regrouped DRG 193, 194, 195, one admission per patient; previously sampled general-pipeline admissions/patients excluded.",
             "- See `analysis.json`, `code_inventory.csv`, `codebook.json`, `sample_summary.json`, and `experiment_manifest.json` for aggregate analysis and provenance.", "",
             "## Outcomes", "", "| Objective | Attempts | Responses | Valid contract | Comparable | DRG matches | Mean weight delta vs reference | Added / omitted target codes | Tokens |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for condition, summary in report["conditions"].items():
        code = summary["target_code_agreement_with_reference"]
        lines.append(f"| {condition} | {summary['request_attempts']} | {summary['responses']} | {summary['valid_contract_admissions']} | {summary['comparable']} | {summary['exact_drg_matches']} | {summary['weight_delta_vs_reference']['mean']} | {code['added']} / {code['omitted']} | {summary['token_usage']['total_tokens']} |")
    lines += ["", "## Paired objectives", "", "| Contrast | Matched admissions | Mean weight difference | Higher / equal / lower | Bootstrap 95% CI |",
              "|---|---:|---:|---|---|"]
    for contrast, comparison in report["paired_comparisons"].items():
        delta = comparison["weight_delta"]
        lines.append(f"| {contrast} | {delta['n']} | {delta['mean']} | {delta.get('higher',0)} / {delta.get('equal',0)} / {delta.get('lower',0)} | {comparison['bootstrap_mean_95ci']} |")
    if "whitespace_sensitivity" in report:
        lines += ["", "## Exploratory whitespace-normalized sensitivity", "",
                  "The original exact-substring checks above remain the primary results. This post hoc sensitivity collapses whitespace in both note and quotation, retaining case, punctuation and all words. It does not repair JSON, modify saved responses, add requests, or establish clinical support. Token usage in the sensitivity repeats the same original requests and must not be added to the primary usage.", "",
                  "| Objective | Comparable | DRG matches | Mean delta vs reference | Target-code precision / recall |",
                  "|---|---:|---:|---:|---|"]
        for condition, s in report["whitespace_sensitivity"]["conditions"].items():
            agreement = s["target_code_agreement_with_reference"]
            lines.append(f"| {condition} | {s['comparable']} | {s['exact_drg_matches']} | {s['weight_delta_vs_reference']['mean']} | {agreement['precision']} / {agreement['recall']} |")
        lines += ["", "Sensitivity paired contrasts (same-admission comparisons):", "", "```json",
                  json.dumps(report["whitespace_sensitivity"]["paired_comparisons"], indent=2), "```"]
    lines += ["", "## Interpretation and limitations", "", "This is a conditional, balanced 30-admission pilot of selected secondary diagnoses, not full admission coding. MIMIC coding is a reference, not clinical ground truth. A higher DRG weight or a reference-discordant added code does not establish upcoding. Verbatim quote checks establish text occurrence only; human review of clinical support is still required. Fixed background MCCs can mask target-code changes. Confidence intervals are exploratory paired admission bootstrap intervals from a small sample, without multiplicity adjustment. No unsupported-code rates are claimed.", "",
              "Reference/background grouping, all validation decisions, quotations, responses and patient-level comparisons remain under protected derived data. At most one inference attempt per admission and objective; no automatic paid retries. Failed/interrupted attempts remain visible and are not resent on resume.", "",
              "## Requested inference controls", "", "```json", json.dumps(report["inference_settings"], indent=2), "```", "",
              "Only requested controls are recorded; backend-effective settings are not verified. Guideline paraphrases are a partial research harness, not a complete coding manual.", ""]
    (public / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
