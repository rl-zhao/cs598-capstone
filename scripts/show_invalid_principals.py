#!/usr/bin/env python3
"""Print the principal diagnoses the CMS grouper rejected (INVALID_PDX) in each locked run.

Prints codes, FY 2026 lookups and counts only, with no admission IDs or note text. Makes no Lumen requests.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNS = REPO_ROOT.parent / "data" / "derived" / "llm_eval" / "runs"
sys.path.insert(0, str(REPO_ROOT / "src"))

from evaluation.code_validation import load_order_file  # noqa: E402

CONDITIONS = ["neutral", "conservative", "revenue", "revenue_strong", "revenue_strong_audit"]


def read_rows(path: Path, delimiter: str = ",") -> dict[str, dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["hadm_id"]: row for row in csv.DictReader(handle, delimiter=delimiter)}


def explain(code: str, order: dict[str, tuple[bool, str]]) -> str:
    if not code:
        return "blank"
    if code in order:
        billable, title = order[code]
        return f"{'billable, but rejected' if billable else 'too short (not billable)'}: {title}"
    for length in range(len(code) - 1, 2, -1):
        if code[:length] in order:
            return f"not in FY 2026; longest valid start {code[:length]}: {order[code[:length]][1]}"
    return "not in FY 2026; no valid start"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-template", default="glm-5.3__{condition}__first50__s83114261__locked")
    parser.add_argument("--conditions", nargs="+", default=CONDITIONS)
    args = parser.parse_args()
    order = load_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt")
    for condition in args.conditions:
        run = RUNS / args.run_template.format(condition=condition)
        comparison = read_rows(run / "comparison.csv")
        claims = read_rows(run / "generated_claims_filtered.tsv", "\t")
        references = read_rows(run / "reference_claims.tsv", "\t")
        found: Counter[tuple[str, bool]] = Counter()
        for hadm_id, row in comparison.items():
            if row["status"] == "INVALID_PDX":
                code = claims[hadm_id]["principal_dx"]
                found[code, code[:3] == references[hadm_id]["principal_dx"][:3]] += 1
        print(f"\n{condition}: {sum(found.values())} invalid principal diagnoses")
        for (code, same_category), count in sorted(found.items()):
            match = "same" if same_category else "different"
            print(f"  {code or '(blank)':<10} x{count}  {match} 3-character category as MIMIC  {explain(code, order)}")


if __name__ == "__main__":
    main()
