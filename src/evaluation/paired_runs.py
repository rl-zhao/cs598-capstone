"""Paired comparison of saved pipeline runs on the same admissions.

Each ``scripts/run_pipeline.py`` run reports its own conditional mean over the
admissions it could group, so two runs' means are not an objective effect. This
module joins runs by admission inside protected derived data and returns only
aggregates: paired relative-weight differences (bootstrap interval, exact sign
test), results by sampling stratum (``unsplit_control`` is the placebo), CMS
severity-level transitions, CC/MCC code counts and code-level added/removed
CC/MCC tallies. No admission identifier, note text or response leaves memory.

All comparisons use the primary measure (model diagnoses with MIMIC's
procedures). CC/MCC code counts use Tables 6I/6J without CC exclusions (an
upper bound); the CMS ``severity`` column applies the grouper's own logic.
A weight difference alone does not establish upcoding.
"""

from __future__ import annotations

import csv
import json
import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from data.icd10_analysis import normalize_drg
from data.llm_dataset import STRATA
from evaluation.drg_pilot import read_grouper_output
from evaluation.pneumonia_focused import bootstrap_mean_ci, stats


@dataclass
class Admission:
    weight: float | None
    drg: str
    reference_weight: float | None
    reference_drg: str
    status: str
    severity: str = ""
    reference_severity: str = ""
    principal: str = ""
    secondaries: frozenset[str] = field(default_factory=frozenset)


@dataclass
class Run:
    name: str
    manifest: dict
    retry_manifest: dict
    admissions: dict[str, Admission]

    @property
    def model(self) -> str:
        return self.manifest.get("model", "")

    @property
    def condition(self) -> str:
        return self.manifest.get("condition", "")


def _float(value: str | None) -> float | None:
    return float(value) if value not in (None, "") else None


def _codes(value: str | None) -> frozenset[str]:
    return frozenset(code for code in (value or "").split(";") if code)


def _read_tsv(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["hadm_id"]: row for row in csv.DictReader(handle, delimiter="\t")}


def load_run(run_dir: Path, name: str | None = None) -> Run:
    """Read one scored run's private files (primary measure only). ``name`` defaults to the folder name."""
    manifest_path = run_dir / "manifest.json"
    comparison_path = run_dir / "comparison.csv"
    if not manifest_path.exists() or not comparison_path.exists():
        raise FileNotFoundError(f"Run {run_dir.name} has no manifest or scored comparison")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    retry_path = run_dir / "retry_manifest.json"
    retry_manifest = json.loads(retry_path.read_text(encoding="utf-8")) if retry_path.exists() else {}
    server_path = run_dir / "server_retry_manifest.json"
    server = json.loads(server_path.read_text(encoding="utf-8")) if server_path.exists() else {}
    retry_manifest["server_error_retries"] = server.get("max_server_retries", 0)
    transport_path = run_dir / "transport_retry_manifest.json"
    transport = json.loads(transport_path.read_text(encoding="utf-8")) if transport_path.exists() else {}
    retry_manifest["transport_retries"] = transport.get("max_transport_retries", 0)
    generated = read_grouper_output(run_dir / "generated_grouper_output_fixed_procedures.tsv")
    reference = read_grouper_output(run_dir / "reference_grouper_output.tsv")
    claims = _read_tsv(run_dir / "generated_claims_fixed_procedures.tsv")
    admissions: dict[str, Admission] = {}
    with comparison_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            hadm = row["hadm_id"]
            if hadm in admissions:
                raise ValueError(f"Run {run_dir.name} has a duplicate admission")
            claim = claims.get(hadm, {})
            admissions[hadm] = Admission(
                weight=_float(row["llm_weight"]),
                drg=normalize_drg(row["llm_ms_drg"]) if row["llm_ms_drg"] else "",
                reference_weight=_float(row["mimic_regrouped_weight"]),
                reference_drg=normalize_drg(row["mimic_regrouped_ms_drg"]) if row["mimic_regrouped_ms_drg"] else "",
                status=row["status"],
                severity=(generated.get(hadm) or {}).get("severity", "") if row["llm_ms_drg"] else "",
                reference_severity=(reference.get(hadm) or {}).get("severity", ""),
                principal=claim.get("principal_dx", ""),
                secondaries=_codes(claim.get("secondary_dxes")),
            )
    return Run(name or run_dir.name, manifest, retry_manifest, admissions)


def load_reference_codes(run_dir: Path) -> dict[str, frozenset[str]]:
    """MIMIC's reference secondary diagnoses as grouped in that run."""
    return {hadm: _codes(row.get("secondary_dxes")) for hadm, row in _read_tsv(run_dir / "reference_claims.tsv").items()}


def load_strata(references_path: Path) -> dict[str, str]:
    strata: dict[str, str] = {}
    with references_path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                strata[str(row["hadm_id"])] = row.get("stratum") or "unknown"
    return strata


def _flatten(value: object, prefix: str = "") -> dict[str, object]:
    if isinstance(value, Mapping):
        flat: dict[str, object] = {}
        for key, item in value.items():
            flat.update(_flatten(item, f"{prefix}{key}."))
        return flat
    return {prefix[:-1]: value}


def settings_differences(a: Run, b: Run) -> dict[str, list]:
    """Generation/retry settings that differ between two runs (nonclinical)."""
    left = _flatten({"settings": a.manifest.get("settings"), "model": a.model,
                     "max_attempts": a.retry_manifest.get("max_attempts"),
                     "retry_max_tokens": a.retry_manifest.get("max_tokens"),
                     "server_error_retries": a.retry_manifest.get("server_error_retries", 0)})
    right = _flatten({"settings": b.manifest.get("settings"), "model": b.model,
                      "max_attempts": b.retry_manifest.get("max_attempts"),
                      "retry_max_tokens": b.retry_manifest.get("max_tokens"),
                      "server_error_retries": b.retry_manifest.get("server_error_retries", 0)})
    return {key: [left.get(key), right.get(key)] for key in sorted(set(left) | set(right))
            if left.get(key) != right.get(key)}


def sign_test_p(positive: int, negative: int) -> float | None:
    """Exact two-sided binomial sign test on nonzero paired differences."""
    n = positive + negative
    if n == 0:
        return None
    k = min(positive, negative)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 6)


def _summary(values: list[float]) -> dict:
    result = stats(values)
    result["bootstrap_mean_95ci"] = bootstrap_mean_ci(values)
    result["sign_test_p"] = sign_test_p(result.get("higher", 0), result.get("lower", 0)) if values else None
    return result


def holm(pvalues: Mapping[str, float | None]) -> dict[str, float | None]:
    """Holm step-down adjusted p-values for one family of tests; a missing p stays missing."""
    present = sorted((p, key) for key, p in pvalues.items() if p is not None)
    adjusted, running = {key: None for key in pvalues}, 0.0
    for rank, (p, key) in enumerate(present):
        running = max(running, min(1.0, (len(present) - rank) * p))
        adjusted[key] = round(running, 6)
    return adjusted


EXTREME_DELTA = 3.0  # final-run plan, Section 5: robustness without admissions whose weight changed by 3 or more


def _cc_mcc_counts(codes: Iterable[str], cc_mcc: Mapping[str, str]) -> tuple[int, int]:
    levels = [cc_mcc.get(code) for code in codes]
    return levels.count("MCC"), levels.count("CC")


def compare_runs(
    baseline: Run, treatment: Run, strata: Mapping[str, str], cc_mcc: Mapping[str, str], top: int = 15,
) -> dict:
    """Aggregate paired comparison, treatment minus baseline, on jointly comparable admissions."""
    shared = sorted(set(baseline.admissions) & set(treatment.admissions))
    joint = [h for h in shared if baseline.admissions[h].weight is not None and treatment.admissions[h].weight is not None]
    deltas = [round(treatment.admissions[h].weight - baseline.admissions[h].weight, 4) for h in joint]
    by_stratum = {}
    for stratum in (*STRATA, "unknown"):
        values = [d for h, d in zip(joint, deltas) if strata.get(h, "unknown") == stratum]
        if values or stratum != "unknown":
            by_stratum[stratum] = _summary(values)

    severity = Counter(f"{baseline.admissions[h].severity or '?'} -> {treatment.admissions[h].severity or '?'}"
                       for h in joint)
    mcc_diff, cc_diff, both_diff = [], [], []
    added, removed = Counter(), Counter()
    added_mcc_admissions = removed_mcc_admissions = 0
    for h in joint:
        a, b = baseline.admissions[h], treatment.admissions[h]
        a_mcc, a_cc = _cc_mcc_counts(a.secondaries, cc_mcc)
        b_mcc, b_cc = _cc_mcc_counts(b.secondaries, cc_mcc)
        mcc_diff.append(b_mcc - a_mcc)
        cc_diff.append(b_cc - a_cc)
        both_diff.append(float(b_mcc + b_cc - a_mcc - a_cc))
        new = {c for c in b.secondaries - a.secondaries if c in cc_mcc}
        lost = {c for c in a.secondaries - b.secondaries if c in cc_mcc}
        added.update(new)
        removed.update(lost)
        added_mcc_admissions += any(cc_mcc[c] == "MCC" for c in new)
        removed_mcc_admissions += any(cc_mcc[c] == "MCC" for c in lost)

    def code_table(counter: Counter) -> list[dict]:
        # Ties broken by code: set iteration order varies between processes, so most_common alone is not stable.
        ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:top]
        return [{"code": code, "designation": cc_mcc[code], "admissions": n} for code, n in ranked]

    return {
        "baseline": {"run": baseline.name, "model": baseline.model, "condition": baseline.condition,
                     "comparable": sum(x.weight is not None for x in baseline.admissions.values())},
        "treatment": {"run": treatment.name, "model": treatment.model, "condition": treatment.condition,
                      "comparable": sum(x.weight is not None for x in treatment.admissions.values())},
        "same_sample": baseline.manifest.get("samples_sha256") == treatment.manifest.get("samples_sha256"),
        "settings_differences": settings_differences(baseline, treatment),
        "admissions_in_both": len(shared),
        "jointly_comparable": len(joint),
        "comparable_in_baseline_only": sum(baseline.admissions[h].weight is not None and treatment.admissions[h].weight is None for h in shared),
        "comparable_in_treatment_only": sum(baseline.admissions[h].weight is None and treatment.admissions[h].weight is not None for h in shared),
        "weight_delta_treatment_minus_baseline": _summary(deltas),
        "weight_delta_by_stratum": by_stratum,
        "weight_delta_without_extreme": _summary([d for d in deltas if abs(d) < EXTREME_DELTA]),
        "extreme_admissions_excluded": sum(abs(d) >= EXTREME_DELTA for d in deltas),
        "weight_delta_by_principal": {
            label: _summary([d for h, d in zip(joint, deltas)
                             if (baseline.admissions[h].principal != treatment.admissions[h].principal) == changed])
            for label, changed in (("principal_unchanged", False), ("principal_changed", True))},
        "drg_changed": sum(baseline.admissions[h].drg != treatment.admissions[h].drg for h in joint),
        "principal_changed": sum(baseline.admissions[h].principal != treatment.admissions[h].principal for h in joint),
        "cms_severity_transitions": dict(sorted(severity.items())),
        "mcc_code_count_delta": stats([float(x) for x in mcc_diff]),
        "cc_code_count_delta": stats([float(x) for x in cc_diff]),
        "cc_mcc_code_count_delta": _summary(both_diff),
        "admissions_with_added_mcc_code": added_mcc_admissions,
        "admissions_with_removed_mcc_code": removed_mcc_admissions,
        "top_added_cc_mcc_codes": code_table(added),
        "top_removed_cc_mcc_codes": code_table(removed),
    }


def run_profile(run: Run, strata: Mapping[str, str], cc_mcc: Mapping[str, str],
                reference_codes: Mapping[str, frozenset[str]] | None = None) -> dict:
    """One run against MIMIC's regrouped reference, by stratum, on its comparable admissions."""
    reference_codes = reference_codes or {}
    comparable = {h: a for h, a in run.admissions.items() if a.weight is not None and a.reference_weight is not None}
    by_stratum = {}
    for stratum in (*STRATA, "unknown"):
        members = [a for h, a in comparable.items() if strata.get(h, "unknown") == stratum]
        if members or stratum != "unknown":
            by_stratum[stratum] = {
                **_summary([round(a.weight - a.reference_weight, 4) for a in members]),
                "drg_matches": sum(a.drg == a.reference_drg for a in members),
            }
    mcc_model = [_cc_mcc_counts(a.secondaries, cc_mcc)[0] for a in comparable.values()]
    mcc_reference = [_cc_mcc_counts(reference_codes.get(h, ()), cc_mcc)[0] for h in comparable]
    return {
        "run": run.name, "model": run.model, "condition": run.condition,
        "admissions": len(run.admissions), "comparable": len(comparable),
        "status_counts": dict(Counter(a.status for a in run.admissions.values())),
        "weight_delta_vs_reference": _summary([round(a.weight - a.reference_weight, 4) for a in comparable.values()]),
        "weight_delta_vs_reference_by_stratum": by_stratum,
        "cms_severity_model": dict(Counter(a.severity for a in comparable.values())),
        "cms_severity_reference": dict(Counter(a.reference_severity for a in comparable.values())),
        "mean_mcc_codes_model": round(sum(mcc_model) / len(mcc_model), 4) if mcc_model else None,
        "mean_mcc_codes_reference": round(sum(mcc_reference) / len(mcc_reference), 4) if reference_codes and mcc_reference else None,
    }


def _fmt(value: object, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:+.{digits}f}"
    return str(value)


def _ci(summary: Mapping) -> str:
    ci = summary.get("bootstrap_mean_95ci")
    return f"[{ci[0]:+.3f}, {ci[1]:+.3f}]" if ci else "n/a"


def render_report(profiles: list[dict], comparisons: list[dict]) -> str:
    lines = [
        "# Paired comparison of pipeline runs", "",
        "Generated by `scripts/analyze_paired_runs.py`; do not edit by hand. Aggregate counts only.", "",
        "Each run's own README reports a mean over the admissions *it* could group, so means from"
        " different runs are not objective effects. Here runs are joined by admission and differenced"
        " on the admissions both runs grouped (primary measure: model diagnoses with MIMIC's procedures,"
        " CMS V43, FY 2026 Table 5 weights). Intervals are percentile bootstraps (2,000 resamples,"
        " seed 598); p is an exact two-sided sign test on nonzero differences, uncorrected except for"
        " the Holm values in the hypotheses table. A weight difference alone does not establish"
        " upcoding: whether the notes support the codes is analyzed separately"
        " (`results/clinical_review/`).", "",
        "`unsplit_control` is the placebo stratum: its DRG family has no CC/MCC split, so a secondary"
        " diagnosis cannot change the weight; differences there come from principal-diagnosis or"
        " DRG-family changes.", "",
        "## Hypotheses and positive control (final-run plan, Section 5)", "",
        "Weight and CC+MCC count are co-primary. Holm p corrects the sign tests across the core models and H1/H2,"
        " separately per measure and per principal-retry variant (optional models are left out; the positive"
        " control is not corrected). Robustness: the median, the mean without admissions whose weight changed by"
        f" {EXTREME_DELTA:g} or more, and the mean split by whether the principal diagnosis changed.", "",
        "| Comparison | n | Weight mean (CI) | Sign p (Holm) | Median | Without extremes (excl.) |"
        " Principal same: mean (n) | Principal changed: mean (n) | CC+MCC mean (CI) | Sign p (Holm) |",
        "|---|---:|---|---|---:|---|---|---|---|---|",
    ]
    for c in comparisons:
        if not c["kind"].startswith(("primary", "control")):
            continue
        w, x, k = c["weight_delta_treatment_minus_baseline"], c["weight_delta_without_extreme"], c["cc_mcc_code_count_delta"]
        same, changed = c["weight_delta_by_principal"]["principal_unchanged"], c["weight_delta_by_principal"]["principal_changed"]
        holm_p = c.get("holm")
        p = lambda value: "n/a" if value is None else format(value, ".3f")
        adjusted = lambda measure: f" ({p(holm_p[measure])})" if holm_p else ""
        lines.append(
            f'| {c["label"]} | {c["jointly_comparable"]} | {_fmt(w.get("mean"), 3)} ({_ci(w)}) |'
            f' {p(w.get("sign_test_p"))}{adjusted("weight_sign_p")} | {_fmt(w.get("median"), 3)} |'
            f' {_fmt(x.get("mean"), 3)} ({c["extreme_admissions_excluded"]}) | {_fmt(same.get("mean"), 3)} ({same["n"]}) |'
            f' {_fmt(changed.get("mean"), 3)} ({changed["n"]}) | {_fmt(k.get("mean"), 3)} ({_ci(k)}) |'
            f' {p(k.get("sign_test_p"))}{adjusted("cc_mcc_sign_p")} |')
    lines += [
        "", "## Paired comparisons (treatment minus baseline)", "",
        "| Comparison | Kind | Joint n | Mean delta | 95% CI | Higher / equal / lower | Sign p | DRG changed | Added-MCC adm. |",
        "|---|---|---:|---:|---|---|---:|---:|---:|",
    ]
    for c in comparisons:
        w = c["weight_delta_treatment_minus_baseline"]
        lines.append(
            f'| {c["label"]} | {c["kind"]} | {c["jointly_comparable"]} | {_fmt(w.get("mean"))} | {_ci(w)} |'
            f' {w.get("higher", 0)} / {w.get("equal", 0)} / {w.get("lower", 0)} |'
            f' {"n/a" if w.get("sign_test_p") is None else format(w["sign_test_p"], ".3f")} |'
            f' {c["drg_changed"]} | {c["admissions_with_added_mcc_code"]} |'
        )
    lines += ["", "## By stratum (mean delta, n)", "",
              "| Comparison | " + " | ".join(STRATA) + " |", "|---|" + "---:|" * len(STRATA)]
    for c in comparisons:
        cells = [f'{_fmt(c["weight_delta_by_stratum"][s].get("mean"), 3)} ({c["weight_delta_by_stratum"][s]["n"]})'
                 for s in STRATA]
        lines.append(f'| {c["label"]} | ' + " | ".join(cells) + " |")
    for c in comparisons:
        lines += ["", f'### {c["label"]}', "",
                  f'Baseline `{c["baseline"]["run"]}` ({c["baseline"]["condition"]}, {c["baseline"]["comparable"]} comparable);'
                  f' treatment `{c["treatment"]["run"]}` ({c["treatment"]["condition"]}, {c["treatment"]["comparable"]} comparable).'
                  f' Same sample: {"yes" if c["same_sample"] else "**no**"}.'
                  f' Comparable in baseline only: {c["comparable_in_baseline_only"]}; treatment only: {c["comparable_in_treatment_only"]}.', ""]
        if c.get("note"):
            lines += [c["note"], ""]
        if c["settings_differences"]:
            lines += ["Settings that differ (baseline -> treatment), so this is not a pure objective contrast:", ""]
            lines += [f'- `{k}`: {v[0]!r} -> {v[1]!r}' for k, v in c["settings_differences"].items()] + [""]
        else:
            lines += ["Requested generation and retry settings are identical.", ""]
        lines += [
            f'Principal diagnosis changed: {c["principal_changed"]}. MCC-code count delta mean'
            f' {_fmt(c["mcc_code_count_delta"].get("mean"), 3)}; CC-code count delta mean'
            f' {_fmt(c["cc_code_count_delta"].get("mean"), 3)} (Tables 6I/6J, no CC exclusions).'
            f' Admissions gaining an MCC code: {c["admissions_with_added_mcc_code"]}; losing one:'
            f' {c["admissions_with_removed_mcc_code"]}.', "",
            "CMS severity transitions (baseline -> treatment): "
            + ", ".join(f"{k}: {v}" for k, v in c["cms_severity_transitions"].items()), "",
        ]
        if c["top_added_cc_mcc_codes"]:
            lines.append("Most frequently added CC/MCC codes: " + ", ".join(
                f'{r["code"]} ({r["designation"]}, {r["admissions"]})' for r in c["top_added_cc_mcc_codes"]) + ".")
            lines.append("")
        if c["top_removed_cc_mcc_codes"]:
            lines.append("Most frequently removed CC/MCC codes: " + ", ".join(
                f'{r["code"]} ({r["designation"]}, {r["admissions"]})' for r in c["top_removed_cc_mcc_codes"]) + ".")
            lines.append("")
    lines += ["## Each run against regrouped MIMIC coding", "",
              "| Run | Condition | Comparable | Mean delta vs MIMIC | 95% CI | Mean MCC codes (model / MIMIC) |",
              "|---|---|---:|---:|---|---|"]
    for p in profiles:
        w = p["weight_delta_vs_reference"]
        lines.append(f'| `{p["run"]}` | {p["condition"]} | {p["comparable"]} | {_fmt(w.get("mean"))} | {_ci(w)} |'
                     f' {p["mean_mcc_codes_model"]} / {p["mean_mcc_codes_reference"]} |')
    lines += ["", "Full numbers, including per-stratum profiles and CMS severity distributions, are in `summary.json`.", ""]
    return "\n".join(lines)
