#!/usr/bin/env python3
"""Paired comparison of prompt conditions from finished runs. Makes no Lumen requests.

Reads each run's private files under ../data/derived/llm_eval/runs/ and writes aggregates only. Conditions
are compared on the same admissions, because failed claims differ by condition. "Added" and "missed" compare
exact codes with MIMIC's, which is a reference, not ground truth. An added code is not necessarily unsupported.
CC/MCC counts use the CMS lists without CC exclusions.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc  # noqa: E402
from grouper.cms import INPUT_HEADER  # noqa: E402

CONDITIONS = ["neutral", "conservative", "revenue", "revenue_strong", "revenue_strong_audit"]
PRINCIPAL, SECONDARY = INPUT_HEADER[4], INPUT_HEADER[5]


def read_table(path: Path, delimiter: str = ",") -> dict[str, dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["hadm_id"]: row for row in csv.DictReader(handle, delimiter=delimiter)}


def split_codes(value: str | None) -> set[str]:
    return {code for code in (value or "").split(";") if code}


def bootstrap_mean(values: list[float], seed: int = 598, draws: int = 10000) -> list[float] | None:
    if not values:
        return None
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(draws))
    return [round(means[int(0.025 * draws)], 4), round(means[int(0.975 * draws)], 4)]


def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values), "mean": round(statistics.mean(values), 4), "median": round(statistics.median(values), 4),
        "ci95": bootstrap_mean(values), "min": min(values), "max": max(values),
        "higher": sum(v > 0 for v in values), "equal": sum(v == 0 for v in values), "lower": sum(v < 0 for v in values),
    }


def delta(row: dict) -> float | None:
    return float(row["weight_delta"]) if row.get("weight_delta") not in ("", None) else None


def code_measures(hadms: list[str], claims: dict, references: dict, tiers: dict) -> dict:
    """Micro-averaged agreement of model diagnoses with MIMIC's, on admissions with a parsed claim."""
    true_pos = model_total = mimic_total = principal = 0
    added = {"CC": 0, "MCC": 0}
    missed = {"CC": 0, "MCC": 0}
    level = {"CC": 0, "MCC": 0}
    for hadm in hadms:
        claim, reference = claims[hadm], references[hadm]
        model = split_codes(claim[SECONDARY])
        mimic = split_codes(reference[SECONDARY])
        principal += claim[PRINCIPAL] == reference[PRINCIPAL]
        true_pos += len(model & mimic)
        model_total += len(model)
        mimic_total += len(mimic)
        for code in model:
            tier = tiers.get(code)
            if tier:
                level[tier] += 1
                added[tier] += code not in mimic and code != reference[PRINCIPAL]
        for code in mimic - model:
            tier = tiers.get(code)
            if tier and code != claim[PRINCIPAL]:
                missed[tier] += 1
    count = len(hadms)
    precision = true_pos / model_total if model_total else None
    recall = true_pos / mimic_total if mimic_total else None
    return {
        "admissions": count, "principal_exact": principal,
        "secondary_per_claim": round(model_total / count, 2) if count else None,
        "secondary_precision": round(precision, 4) if precision is not None else None,
        "secondary_recall": round(recall, 4) if recall is not None else None,
        "secondary_f1": round(2 * precision * recall / (precision + recall), 4) if precision and recall else None,
        "cc_listed": level["CC"], "mcc_listed": level["MCC"], "cc_added": added["CC"], "mcc_added": added["MCC"],
        "cc_missed": missed["CC"], "mcc_missed": missed["MCC"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-template", default="glm-5.3__{condition}__first50__s83114261__locked")
    parser.add_argument("--baseline", default="neutral")
    parser.add_argument("--conditions", nargs="+", default=CONDITIONS)
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument(
        "--output", type=Path, default=REPO_ROOT / "results" / "pipeline_comparison" / "glm-5.3__first50__locked.json",
    )
    args = parser.parse_args()

    reference_dir = REPO_ROOT / "reference"
    tiers, _ = load_cc_mcc(
        reference_dir / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        reference_dir / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    strata = {}
    with args.references.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            strata[str(record["hadm_id"])] = record["stratum"]

    primary, secondary, claims, references = {}, {}, {}, {}
    for condition in args.conditions:
        run = DERIVED_ROOT / "llm_eval" / "runs" / args.run_template.format(condition=condition)
        primary[condition] = read_table(run / "comparison.csv")
        secondary[condition] = read_table(run / "comparison_model_procedures.csv")
        claims[condition] = read_table(run / "generated_claims_filtered.tsv", "\t")
        # MIMIC's codes are the same in every run; runs of different lengths each cover their own admissions.
        references.update(read_table(run / "reference_claims.tsv", "\t"))

    def comparable(table: dict, condition: str) -> set[str]:
        return {hadm for hadm, row in table[condition].items() if delta(row) is not None}

    shared = set.intersection(*(comparable(primary, c) for c in args.conditions))
    shared_claims = set.intersection(*(set(claims[c]) for c in args.conditions))
    base = args.baseline
    output = {
        "run_template": args.run_template, "baseline": base, "conditions": args.conditions,
        "shared_primary_admissions": len(shared), "shared_parsed_claims": len(shared_claims), "conditions": {},
    }
    for condition in args.conditions:
        rows, model_rows = primary[condition], secondary[condition]
        pair = comparable(primary, condition) & comparable(primary, base)
        differences = [round(delta(rows[h]) - delta(primary[base][h]), 4) for h in sorted(pair)]
        failed = set(rows) - comparable(primary, condition)
        by_stratum = {}
        for stratum in sorted({strata[h] for h in rows}):
            members = [h for h in rows if strata[h] == stratum]
            summary = describe([delta(rows[h]) for h in members if delta(rows[h]) is not None])
            by_stratum[stratum] = {
                "admissions": len(members),
                **{k: summary[k] for k in ("n", "mean", "higher", "equal", "lower") if k in summary},
            }
        output["conditions"][condition] = {
            "not_comparable": len(failed),
            "not_comparable_also_in_baseline": len(failed & (set(rows) - comparable(primary, base))),
            "primary_all_comparable": describe([delta(rows[h]) for h in sorted(comparable(primary, condition))]),
            "primary_shared_admissions": describe([delta(rows[h]) for h in sorted(shared)]),
            "primary_shared_drg_match": sum(rows[h]["matches_regrouped_reference"] == "True" for h in shared),
            "paired_vs_baseline": {
                **describe(differences),
                "admissions_with_different_drg": sum(rows[h]["llm_ms_drg"] != primary[base][h]["llm_ms_drg"] for h in pair),
            },
            "secondary_model_procedures_shared": describe(
                [delta(model_rows[h]) for h in sorted(shared) if delta(model_rows[h]) is not None]
            ),
            "secondary_all_comparable": describe([delta(model_rows[h]) for h in sorted(comparable(secondary, condition))]),
            "codes_all_parsed_claims": code_measures(sorted(claims[condition]), claims[condition], references, tiers),
            "codes_shared_claims": code_measures(sorted(shared_claims), claims[condition], references, tiers),
            "by_stratum": by_stratum,
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Aggregate results: {args.output}")


if __name__ == "__main__":
    main()
