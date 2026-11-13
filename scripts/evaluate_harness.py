#!/usr/bin/env python3
"""Offline check of a selector: how often do its groups contain MIMIC's codes, at what token cost?

Runs on the validation split only, so harness choices are not tuned on the test sample. MIMIC's codes
are used only to score the selector here. Makes no Lumen requests; writes aggregate results only.
Each note is scored once and the scores reused for every budget. MedJev's scores are row-level, so they
stay under ../data/derived/harness_eval/, and rerunning the same command continues from them.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc, normalize_code  # noqa: E402
from data.llm_dataset import iter_split_rows  # noqa: E402
from harness.code_tree import CodeTree, estimate_tokens, select_within_budget  # noqa: E402
from harness.selectors import KeywordSelector, MedJevSelector  # noqa: E402


def share(hits: list[bool]) -> float | None:
    return round(sum(hits) / len(hits), 4) if hits else None


def recall_at_budget(rows, scores_by_row, selector, tree, cc_mcc, budget: int, threshold: float) -> dict:
    principal, secondary, cc, mcc, tokens, groups = [], [], [], [], [], []
    for row, scores in zip(rows, scores_by_row):
        kept = {prefix: score for prefix, score in scores.items() if score >= threshold}
        chosen = tuple(select_within_budget(kept, selector.leaves, tree, budget))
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
    return {
        "recall_principal": share(principal), "recall_secondary": share(secondary),
        "recall_cc": share(cc), "recall_mcc": share(mcc),
        "reference_tokens_median": statistics.median(tokens), "reference_tokens_max": max(tokens),
        "groups_median": statistics.median(groups),
    }


def medjev_scores(rows, selector, cache_path: Path) -> list[dict[str, float]]:
    """Score each note once, appending to a private file so an interrupted run continues."""
    prefixes = sorted(selector.leaves)
    done: dict[str, list[float]] = {}
    if cache_path.exists():
        for line in cache_path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            done[entry["hadm_id"]] = entry["scores"]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    with cache_path.open("a", encoding="utf-8", newline="\n") as handle:
        for index, row in enumerate(rows, 1):
            if row["hadm_id"] not in done:
                scores = selector.scores(row["text"])
                done[row["hadm_id"]] = [round(scores[prefix], 5) for prefix in prefixes]
                handle.write(json.dumps({"hadm_id": row["hadm_id"], "scores": done[row["hadm_id"]]}) + "\n")
                handle.flush()
            print(f"scored {index}/{len(rows)} in {time.time() - start:.0f}s", flush=True)
    return [dict(zip(prefixes, done[row["hadm_id"]])) for row in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selector", choices=["keyword", "medjev"], default="keyword")
    parser.add_argument("--checkpoint", help="Trained MedJev checkpoint folder (required with --selector medjev).")
    parser.add_argument("--admissions", type=int, default=300, help="Validation admissions to score.")
    parser.add_argument("--budgets", type=int, nargs="+", default=[4000, 8000, 16000], help="Token budgets to compare.")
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
    if args.selector == "medjev":
        selector = MedJevSelector(tree, args.checkpoint, max(args.budgets))
        run_name = Path(args.checkpoint).resolve().name
        scores_by_row = medjev_scores(rows, selector, DERIVED_ROOT / "harness_eval" / f"medjev_scores__{run_name}.jsonl")
        results["checkpoint"] = run_name
        results["groups_scoring_at_least_half_median"] = statistics.median(
            sum(score >= 0.5 for score in scores.values()) for scores in scores_by_row
        )
        print("groups scoring at least 0.5, median:", results["groups_scoring_at_least_half_median"], flush=True)
    else:
        selector = KeywordSelector(tree, max(args.budgets))
        scores_by_row = [selector.scores(row["text"]) for row in rows]

    for budget in args.budgets:
        results["budgets"][str(budget)] = recall_at_budget(rows, scores_by_row, selector, tree, cc_mcc, budget, 0.0)
        print(budget, results["budgets"][str(budget)], flush=True)
    if args.selector == "medjev":
        # The ranking above ignores the model's yes/no threshold; this applies it.
        results["budgets_threshold_0.5"] = {
            str(budget): recall_at_budget(rows, scores_by_row, selector, tree, cc_mcc, budget, selector.threshold)
            for budget in args.budgets
        }
        print("threshold 0.5:", results["budgets_threshold_0.5"], flush=True)

    output = REPO_ROOT / "results" / "harness_eval" / f"{args.selector}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Aggregate results: {output}")


if __name__ == "__main__":
    main()
