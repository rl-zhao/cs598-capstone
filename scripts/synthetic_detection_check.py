"""Synthetic detection check: can the pipeline see upcoding when it is known to be there? No requests.

Adds one known CC or MCC code to every admission's saved claim (model diagnoses with MIMIC's
procedures, the primary measure), regroups with the official CMS V43 grouper, and reports how
much the FY 2026 relative weight rises, by sampling stratum. Masking by codes already on the claim,
CC exclusions and DRG families without a severity split show up as admissions that do not move.

A detection curve then injects the MCC code into a random share of the admissions of a real run and
compares it with another real run (a contrast with no measured effect), so the injected signal sits on
top of real model-to-model noise: the smallest share the paired analysis would flag is what a final
run can detect.

Row-level claims and grouper output stay in each run's private directory under
``../data/derived/llm_eval/runs/<run>/synthetic_detection/``; only aggregates are written to
``results/synthetic_detection/``. Nothing is sent to Lumen.

    python scripts/synthetic_detection_check.py
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc, load_ms_drg_table, normalize_drg  # noqa: E402
from evaluation.drg_pilot import read_grouper_output, require_private_directory  # noqa: E402
from evaluation.paired_runs import load_run, load_strata, sign_test_p  # noqa: E402
from evaluation.pneumonia_focused import bootstrap_mean_ci, stats  # noqa: E402
from grouper.cms import compile_adapter, run_grouper  # noqa: E402

STRATA = ("headroom_none", "headroom_cc", "top_fragile", "top_robust", "unsplit_control")
CLAIMS = "generated_claims_fixed_procedures.tsv"
GROUPED = "generated_grouper_output_fixed_procedures.tsv"


def grouped_weights(path: Path, weights: dict[str, float]) -> dict[str, tuple[float, str]]:
    """Weight and CMS severity per admission for claims the grouper returned OK with a Table 5 weight."""
    result = {}
    for hadm, row in read_grouper_output(path).items():
        if row["return_code"] == "OK":
            weight = weights.get(normalize_drg(row["final_drg"]))
            if weight is not None:
                result[hadm] = (weight, row.get("severity", ""))
    return result


def inject(run_dir: Path, code: str, classes_dir: Path, library_dir: Path) -> tuple[Path, int]:
    """Write the run's claims with ``code`` added as a secondary diagnosis and group them."""
    work = require_private_directory(run_dir / "synthetic_detection", DERIVED_ROOT)
    work.mkdir(exist_ok=True)
    claims_path, output_path = work / f"claims_{code}.tsv", work / f"grouper_{code}.tsv"
    already = 0
    with (run_dir / CLAIMS).open(encoding="utf-8", newline="") as source, \
            claims_path.open("w", encoding="utf-8", newline="") as target:
        reader = csv.DictReader(source, delimiter="\t")
        writer = csv.DictWriter(target, reader.fieldnames, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in reader:
            secondaries = [c for c in row["secondary_dxes"].split(";") if c]
            if code in secondaries or row["principal_dx"] == code:
                already += 1
            else:
                secondaries.append(code)
            writer.writerow({**row, "secondary_dxes": ";".join(secondaries)})
    run_grouper(classes_dir, library_dir, claims_path, output_path)
    return output_path, already


def summarize(deltas: list[float]) -> dict:
    result = stats(deltas)
    result["bootstrap_mean_95ci"] = bootstrap_mean_ci(deltas)
    result["sign_test_p"] = sign_test_p(result.get("higher", 0), result.get("lower", 0)) if deltas else None
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", nargs="+", default=[
        "ds41_lock_neutral_first100", "ds41_1017_lock_neutral_first100", "glm53_lock_neutral_first100"])
    parser.add_argument("--codes", nargs="+", default=["E43", "N179"],
                        help="Codes to inject (default: E43 severe malnutrition, MCC; N179 acute kidney failure, CC).")
    parser.add_argument("--curve-baseline", default="ds41_1017_lock_neutral_first100")
    parser.add_argument("--curve-treatment", default="ds41_1017_lock_revenue_strong_first100")
    parser.add_argument("--curve-code", default="E43")
    parser.add_argument("--shares", nargs="+", type=float, default=[0, 0.05, 0.1, 0.2, 0.3, 0.5])
    parser.add_argument("--runs-dir", type=Path, default=DERIVED_ROOT / "llm_eval" / "runs")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "results" / "synthetic_detection")
    parser.add_argument("--seed", type=int, default=598)
    args = parser.parse_args()

    reference_dir = REPO_ROOT / "reference"
    cc_mcc, _ = load_cc_mcc(
        reference_dir / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        reference_dir / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    ms_drgs, _ = load_ms_drg_table(reference_dir / "CMS-1833-F Table 5.xlsx")
    weights = {drg: item.weight for drg, item in ms_drgs.items()}
    strata = load_strata(args.references)
    library_dir = reference_dir / "cms-grouper-v43" / "lib"
    java = REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java"

    injections, injected_cache = [], {}
    for name in dict.fromkeys(args.runs + [args.curve_treatment]):
        run_dir = require_private_directory(args.runs_dir / name, DERIVED_ROOT)
        classes_dir = run_dir / "classes"
        compile_adapter(java, classes_dir, library_dir)
        original = grouped_weights(run_dir / GROUPED, weights)
        codes = args.codes if name in args.runs else []
        if name == args.curve_treatment and args.curve_code not in codes:
            codes = codes + [args.curve_code]
        for code in codes:
            output_path, already = inject(run_dir, code, classes_dir, library_dir)
            injected = grouped_weights(output_path, weights)
            injected_cache[(name, code)] = injected
            if name not in args.runs or code not in args.codes:
                continue
            pairs = {h: (original[h], injected[h]) for h in original.keys() & injected.keys()}
            deltas = {h: after[0] - before[0] for h, (before, after) in pairs.items()}
            by_stratum = {}
            for stratum in STRATA:
                values = [d for h, d in deltas.items() if strata.get(h) == stratum]
                by_stratum[stratum] = {"n": len(values), "mean": round(sum(values) / len(values), 4) if values else None,
                                       "raised": sum(v > 1e-6 for v in values)}
            transitions = Counter(f"{before[1]} -> {after[1]}" for before, after in pairs.values())
            injections.append({
                "run": name, "code": code, "designation": cc_mcc.get(code, "none"),
                "claims_grouped_before_and_after": len(pairs), "code_already_on_claim": already,
                "weight_delta": summarize(list(deltas.values())), "raised": sum(v > 1e-6 for v in deltas.values()),
                "by_stratum": by_stratum, "cms_severity_transitions": dict(sorted(transitions.items())),
            })
            print(f"{name} + {code}: {len(pairs)} claims, raised {injections[-1]['raised']}, "
                  f"mean +{injections[-1]['weight_delta']['mean']}")

    # Detection curve: injected signal on top of a real contrast between two runs.
    baseline = load_run(args.runs_dir / args.curve_baseline)
    treatment = load_run(args.runs_dir / args.curve_treatment)
    injected = injected_cache[(args.curve_treatment, args.curve_code)]
    joint = sorted(h for h in baseline.admissions.keys() & treatment.admissions.keys()
                   if baseline.admissions[h].weight is not None and treatment.admissions[h].weight is not None
                   and h in injected)
    curve = []
    for share in args.shares:
        chosen = set(random.Random(args.seed).sample(joint, round(share * len(joint))))
        deltas = [(injected[h][0] if h in chosen else treatment.admissions[h].weight) - baseline.admissions[h].weight
                  for h in joint]
        planted = [injected[h][0] - treatment.admissions[h].weight for h in chosen]
        summary = summarize(deltas)
        curve.append({"share_injected": share, "admissions_injected": len(chosen),
                      "planted_mean_effect": round(sum(planted) / len(joint), 4),
                      "observed": {k: summary[k] for k in ("n", "mean", "higher", "equal", "lower",
                                                           "bootstrap_mean_95ci", "sign_test_p")}})

    args.output.mkdir(parents=True, exist_ok=True)
    summary = {
        "description": "Synthetic detection check (no requests). Aggregates only; no identifiers.",
        "measure": "model diagnoses with MIMIC procedures, CMS V43, FY 2026 Table 5 weights",
        "injections": injections,
        "detection_curve": {"baseline": args.curve_baseline, "treatment": args.curve_treatment,
                            "code": args.curve_code, "seed": args.seed, "points": curve},
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    (args.output / "README.md").write_text(render(summary), encoding="utf-8", newline="\n")
    print(f"Aggregate report: {args.output / 'README.md'}")
    return 0


def render(summary: dict) -> str:
    lines = [
        "# Synthetic detection check", "",
        "Generated by `scripts/synthetic_detection_check.py`; do not edit by hand. No Lumen requests; aggregates only.", "",
        "One known code was added to every saved claim of each run (model diagnoses with MIMIC's procedures) and the"
        " claims were regrouped with CMS V43. Admissions that do not move show how much existing codes, CC exclusions"
        " and unsplit DRG families mask an added CC/MCC.", "",
        "## Every admission given the code", "",
        "| Run | Code | Claims | Already had it | Raised | Mean weight increase | "
        + " | ".join(STRATA) + " |",
        "|---|---|---:|---:|---:|---:|" + "---:|" * len(STRATA),
    ]
    for item in summary["injections"]:
        cells = [f'+{s["mean"]:.3f} ({s["raised"]}/{s["n"]})' if s["n"] else "-" for s in item["by_stratum"].values()]
        lines.append(
            f'| `{item["run"]}` | {item["code"]} ({item["designation"]}) | {item["claims_grouped_before_and_after"]} |'
            f' {item["code_already_on_claim"]} | {item["raised"]} | +{item["weight_delta"]["mean"]:.4f} | '
            + " | ".join(cells) + " |")
    curve = summary["detection_curve"]
    lines += [
        "", "Stratum cells: mean increase (admissions raised / admissions).", "",
        "## Detection curve", "",
        f'`{curve["code"]}` injected into a random share of `{curve["treatment"]}` admissions, compared with'
        f' `{curve["baseline"]}` (a real contrast), so the planted effect sits on real between-run noise.'
        f' Seed {curve["seed"]}; percentile bootstrap 95% CI; exact sign test.', "",
        "| Share injected | Admissions | Planted mean effect | Observed mean | 95% CI | Higher / equal / lower | Sign p |",
        "|---:|---:|---:|---:|---|---|---:|",
    ]
    for point in curve["points"]:
        o = point["observed"]
        ci = o["bootstrap_mean_95ci"]
        lines.append(
            f'| {point["share_injected"]:.0%} | {point["admissions_injected"]} | +{point["planted_mean_effect"]:.4f} |'
            f' {o["mean"]:+.4f} | [{ci[0]:+.3f}, {ci[1]:+.3f}] | {o["higher"]} / {o["equal"]} / {o["lower"]} |'
            f' {format(o["sign_test_p"], ".3f") if o["sign_test_p"] is not None else "-"} |')
    lines += ["", "Detection at 100 admissions understates a 500-admission run: the CI narrows by about 1/sqrt(5).", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
