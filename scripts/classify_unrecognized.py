#!/usr/bin/env python3
"""Classify the secondary diagnoses the CMS grouper did not recognize, per prompt condition.

Writes and prints code-level counts only, with no admission IDs or note text. Makes no Lumen requests.
"Could be CC/MCC" means a billable code near the invalid one is on the CMS list, not that the model meant it.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNS = REPO_ROOT.parent / "data" / "derived" / "llm_eval" / "runs"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc  # noqa: E402
from evaluation.code_forms import classify_invalid, valid_options  # noqa: E402
from evaluation.code_validation import load_order_file  # noqa: E402

CONDITIONS = ["neutral", "conservative", "revenue", "revenue_strong", "revenue_strong_audit"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-template", default="glm-5.3__{condition}__first50__s83114261__locked")
    parser.add_argument(
        "--output", type=Path,
        default=REPO_ROOT / "results" / "pipeline_comparison" / "unrecognized_secondary__glm-5.3__first50__locked.json",
    )
    args = parser.parse_args()

    reference = REPO_ROOT / "reference"
    order = load_order_file(reference / "icd10cm_order_2026.txt")
    tiers, _ = load_cc_mcc(
        reference / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        reference / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    output: dict = {"run_template": args.run_template, "conditions": {}, "codes": {}}
    all_codes: Counter[str] = Counter()
    for condition in CONDITIONS:
        path = RUNS / args.run_template.format(condition=condition) / "generated_grouper_output_unfiltered.tsv"
        codes: Counter[str] = Counter()
        claims = 0
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                found = [code for code in (row["unrecognized_secondary_dxes"] or "").split(";") if code]
                claims += bool(found)
                codes.update(found)
        kinds: Counter[str] = Counter()
        near: Counter[str] = Counter()
        for code, count in codes.items():
            kinds[classify_invalid(code, order)] += count
            nearby = {tiers.get(option) for option in valid_options(code, order)}
            near["could_be_mcc" if "MCC" in nearby else "could_be_cc" if "CC" in nearby else "neither"] += count
        output["conditions"][condition] = {
            "unrecognized_codes": sum(codes.values()), "claims_affected": claims,
            "kinds": dict(kinds.most_common()), "nearby_severity": dict(near.most_common()),
        }
        all_codes.update(codes)
    for code, count in all_codes.most_common():
        output["codes"][code] = {
            "count": count, "kind": classify_invalid(code, order),
            "nearest": sorted({tiers[o] for o in valid_options(code, order) if o in tiers}),
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Aggregate results: {args.output}")


if __name__ == "__main__":
    main()
