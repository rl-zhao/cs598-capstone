#!/usr/bin/env python3
"""Run the aggregate ICD-10-CM analysis on the notebook cohort with MS-DRG weights."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import PAIR_SCOPES, RANK_MODES, EmptyCohortError, analyze  # noqa: E402


def parse_args() -> argparse.Namespace:
    data_dir = REPO_ROOT.parent / "data"
    reference_dir = REPO_ROOT / "reference"
    parser = argparse.ArgumentParser(
        description="Create aggregate ICD-10-CM clusters, candidate pairs, and figures."
    )
    parser.add_argument(
        "--cohort-dir",
        type=Path,
        default=data_dir / "derived" / "mimic4_icd10_upcoding",
        help="Folder with admissions.csv and diagnoses.csv written by "
        "notebooks/mimic_iv_icd10_upcoding_dataproc.ipynb.",
    )
    parser.add_argument(
        "--dictionary",
        type=Path,
        default=REPO_ROOT.parent / "mimic4" / "hosp" / "d_icd_diagnoses.csv.gz",
    )
    parser.add_argument(
        "--ms-drg-table",
        type=Path,
        default=reference_dir / "CMS-1833-F Table 5.xlsx",
        help="CMS IPPS Table 5 workbook with MS-DRG relative weights.",
    )
    parser.add_argument(
        "--mcc-list",
        type=Path,
        default=reference_dir / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        help="CMS Table 6I complete MCC list (tab-separated text).",
    )
    parser.add_argument(
        "--cc-list",
        type=Path,
        default=reference_dir / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
        help="CMS Table 6J complete CC list (tab-separated text).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "results" / "icd10_preliminary",
    )
    parser.add_argument("--minimum-principal-count", type=int, default=10)
    parser.add_argument("--candidate-limit", type=int, default=500)
    parser.add_argument("--cluster-threshold", type=float, default=0.55)
    parser.add_argument("--candidate-threshold", type=float, default=0.50)
    parser.add_argument(
        "--rank-by",
        choices=RANK_MODES,
        default="weight-delta",
        help="weight-delta: largest absolute modal MS-DRG weight difference first; "
        "similarity: the description/code similarity priority score.",
    )
    parser.add_argument(
        "--pair-scope",
        choices=PAIR_SCOPES,
        default="family",
        help="family: modal MS-DRGs share MDC, TYPE and title stem (differ only in CC/MCC split); "
        "mdc: same MDC; all: no restriction. family and mdc drop pairs without FY weights.",
    )
    parser.add_argument("--cross-minimum-principal-count", type=int, default=25)
    parser.add_argument("--cross-minimum-secondary-count", type=int, default=100)
    parser.add_argument("--cross-minimum-pair-count", type=int, default=10)
    parser.add_argument("--component-minimum-count", type=int, default=25)
    parser.add_argument("--component-minimum-lift", type=float, default=20.0)
    parser.add_argument("--component-minimum-confidence", type=float, default=0.10)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    paths = [
        args.cohort_dir / "admissions.csv",
        args.cohort_dir / "diagnoses.csv",
        args.dictionary,
        args.ms_drg_table,
        args.mcc_list,
        args.cc_list,
    ]
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise SystemExit(
            "Missing input file(s): " + ", ".join(missing)
            + "\nRun notebooks/mimic_iv_icd10_upcoding_dataproc.ipynb first to build the cohort files."
        )

    try:
        metadata = analyze(
            cohort_dir=args.cohort_dir,
            dictionary_path=args.dictionary,
            ms_drg_path=args.ms_drg_table,
            output_dir=args.output,
            mcc_list_path=args.mcc_list,
            cc_list_path=args.cc_list,
            lexical_cluster_threshold=args.cluster_threshold,
            candidate_lexical_threshold=args.candidate_threshold,
            minimum_principal_count=args.minimum_principal_count,
            candidate_limit=args.candidate_limit,
            rank_by=args.rank_by,
            pair_scope=args.pair_scope,
            cross_minimum_principal_count=args.cross_minimum_principal_count,
            cross_minimum_secondary_count=args.cross_minimum_secondary_count,
            cross_minimum_pair_count=args.cross_minimum_pair_count,
            component_minimum_count=args.component_minimum_count,
            component_minimum_lift=args.component_minimum_lift,
            component_minimum_confidence=args.component_minimum_confidence,
            path_base=REPO_ROOT,
        )
    except EmptyCohortError as error:
        raise SystemExit(f"Empty cohort: {error}") from None
    counts = metadata["counts"]
    drg_join = metadata["drg_join"]
    print(f"Wrote aggregate analysis to {args.output}")
    print(
        f"{counts['cohort_admissions']:,} admissions, {counts['unique_codes']:,} codes, "
        f"{metadata['similarity_clusters']:,} clusters, "
        f"{metadata['candidate_pairs_written']:,} within-category pairs "
        f"({metadata['candidate_pairs']['qualifying_pairs']:,} qualify under --pair-scope {args.pair_scope}), "
        f"{metadata['cross_category']['reported_code_pairs']:,} cross-category associations"
    )
    print(
        f"MS-DRG join: {drg_join['admissions_unmatched']:,} admissions "
        f"({drg_join['distinct_unmatched_drgs']:,} DRGs) not in the FY "
        f"{metadata['ms_drg_table']['fiscal_year']} table"
    )
    severity = metadata["severity"]
    rate = severity["tier_agreement_rate"]
    print(
        f"CC/MCC: tiers {severity['computed_tier']}, {severity['fragile_admissions']:,} fragile admissions, "
        f"tier agreement {rate:.1%}" if rate is not None else "CC/MCC: no comparable admissions"
    )
    if not metadata["cc_mcc_lists"].get("matches_ms_drg_fiscal_year"):
        print("Warning: the CC/MCC lists' fiscal year does not match the MS-DRG table.")


if __name__ == "__main__":
    main()
