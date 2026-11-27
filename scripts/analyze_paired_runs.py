"""Paired, stratified comparison of saved pipeline runs; no Lumen requests.

Reads each run's private files under ../data/derived/llm_eval/runs/ and writes
aggregate-only output to results/paired_comparisons/. Prints run names and
counts only, never admission identifiers or clinical content.

    python scripts/analyze_paired_runs.py [--config configs/paired_comparisons.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc  # noqa: E402
from evaluation.paired_runs import (  # noqa: E402
    compare_runs, holm, load_reference_codes, load_run, load_strata, render_report, run_profile,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "paired_comparisons.json")
    parser.add_argument("--runs-dir", type=Path, default=DERIVED_ROOT / "llm_eval" / "runs")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "results" / "paired_comparisons")
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    reference_dir = REPO_ROOT / "reference"
    cc_mcc, _ = load_cc_mcc(
        reference_dir / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        reference_dir / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    strata = load_strata(args.references)

    names = list(dict.fromkeys(config.get("profiles", []) + [
        name for c in config["comparisons"] for name in (c["baseline"], c["treatment"])
    ]))
    # Runs not finished (or not received) on this machine are skipped, so the config can list planned runs.
    missing = [name for name in names if not (args.runs_dir / name / "comparison.csv").exists()]
    for name in missing:
        print(f"Skipping {name}: no scored run on this machine yet")
    runs = {name: load_run(args.runs_dir / name, name) for name in names if name not in missing}
    profiles = [run_profile(runs[name], strata, cc_mcc, load_reference_codes(args.runs_dir / name))
                for name in config.get("profiles", []) if name in runs]
    comparisons = []
    for spec in config["comparisons"]:
        if spec["baseline"] not in runs or spec["treatment"] not in runs:
            continue
        result = compare_runs(runs[spec["baseline"]], runs[spec["treatment"]], strata, cc_mcc)
        comparisons.append({"label": spec["label"], "kind": spec.get("kind", ""), "note": spec.get("note", ""),
                            "optional": bool(spec.get("optional")), **result})
        unknown = result["weight_delta_by_stratum"].get("unknown", {}).get("n", 0)
        print(f'{spec["label"]}: {result["jointly_comparable"]} jointly comparable'
              + (f", {unknown} without a current-sample stratum" if unknown else ""))

    # Holm across core models and H1/H2 (final-run plan, Section 5), per measure and principal-retry variant.
    for kind in {c["kind"] for c in comparisons if c["kind"].startswith("primary")}:
        family = [c for c in comparisons if c["kind"] == kind and not c["optional"]]
        for measure, field in (("weight", "weight_delta_treatment_minus_baseline"), ("cc_mcc", "cc_mcc_code_count_delta")):
            adjusted = holm({c["label"]: c[field].get("sign_test_p") for c in family})
            for c in family:
                c.setdefault("holm", {"family_size": len(family)})[f"{measure}_sign_p"] = adjusted[c["label"]]

    args.output.mkdir(parents=True, exist_ok=True)
    summary = {
        "description": "Aggregate paired comparisons of saved pipeline runs (primary measure). No identifiers.",
        "config": args.config.name,
        "cc_mcc_source": "FY 2026 Tables 6I/6J, no CC exclusions",
        "profiles": profiles,
        "comparisons": comparisons,
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    (args.output / "README.md").write_text(render_report(profiles, comparisons), encoding="utf-8", newline="\n")
    print(f"Aggregate report: {args.output / 'README.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
