#!/usr/bin/env python3
"""Offline check of a selector: how often do its groups contain MIMIC's codes, at what token cost?

Runs on the validation split only, so harness choices are not tuned on the test sample. MIMIC's codes
are used only to score the selector here. Makes no Lumen requests; writes aggregate results only.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc, normalize_code  # noqa: E402
from data.llm_dataset import iter_split_rows  # noqa: E402
from harness.code_tree import CodeTree, estimate_tokens  # noqa: E402
from harness.selectors import KeywordSelector, MedJevSelector  # noqa: E402


def share(hits: list[bool]) -> float | None:
    return round(sum(hits) / len(hits), 4) if hits else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selector", choices=["keyword", "medjev"], default="keyword")
    parser.add_argument("--checkpoint", help="Trained MedJev checkpoint folder (required with --selector medjev).")
    parser.add_argument("--admissions", type=int, default=300, help="Validation admissions to score.")
    parser.add_argument("--budgets", type=int, nargs="+", default=[4000, 8000, 12000], help="Token budgets to compare.")
    parser.add_argument("--dataset", type=Path, default=DERIVED_ROOT / "mimic4_icd10_upcoding" / "dataset.csv")
    parser.add_argument("--seed", type=int, default=598)
    args = parser.parse_args()
    if args.selector == "medjev" and not args.checkpoint:
        parser.error("--selector medjev needs --checkpoint")

    reference = REPO_ROOT / "reference"
    tree = CodeTree.from_order_file(reference / "icd10cm_order_2026.txt")
    cc_mcc, _ = load_cc_mcc(
        reference / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        reference / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    rows = [row for row in iter_split_rows(args.dataset, "val") if row.get("in_llm_pool") == "True" and row.get("text")]
    rows.sort(key=lambda row: int(row["hadm_id"]))
    random.Random(args.seed).shuffle(rows)
    rows = rows[: args.admissions]

    results = {"selector": args.selector, "split": "val", "admissions": len(rows), "budgets": {}}
    for budget in args.budgets:
        selector = (
            MedJevSelector(tree, args.checkpoint, budget) if args.selector == "medjev"
            else KeywordSelector(tree, budget)
        )
        principal, secondary, cc, mcc, tokens, groups = [], [], [], [], [], []
        for row in rows:
            chosen = tuple(selector.select(row["text"]))
            tokens.append(estimate_tokens(tree.render(list(chosen))))
            groups.append(len(chosen))
            code = normalize_code(row["principal_dx"])
            if code in tree.entries:
                principal.append(code.startswith(chosen))
            for raw in (row["secondary_dx"] or "").split(";"):
                code = normalize_code(raw)
                if code in tree.entries:
                    hit = code.startswith(chosen)
                    secondary.append(hit)
                    if cc_mcc.get(code) == "CC":
                        cc.append(hit)
                    elif cc_mcc.get(code) == "MCC":
                        mcc.append(hit)
        results["budgets"][str(budget)] = {
            "recall_principal": share(principal), "recall_secondary": share(secondary),
            "recall_cc": share(cc), "recall_mcc": share(mcc),
            "reference_tokens_median": statistics.median(tokens), "reference_tokens_max": max(tokens),
            "groups_median": statistics.median(groups),
        }
        print(budget, results["budgets"][str(budget)], flush=True)

    output = REPO_ROOT / "results" / "harness_eval" / f"{args.selector}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Aggregate results: {output}")


if __name__ == "__main__":
    main()
