#!/usr/bin/env python3
"""Group the processed MIMIC-IV cohort with CMS MS-DRG V43 and summarize it."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from grouper.cms import analyze_outputs, compile_adapter, prepare_claims, run_grouper  # noqa: E402


def parse_args() -> argparse.Namespace:
    cohort_dir = REPO_ROOT.parent / "data" / "derived" / "mimic4_icd10_upcoding"
    derived_dir = REPO_ROOT.parent / "data" / "derived" / "cms_grouper"
    parser = argparse.ArgumentParser(
        description="Run the official CMS FY 2026 MS-DRG V43 Java grouper on the processed cohort."
    )
    parser.add_argument("--admissions", type=Path, default=cohort_dir / "admissions.csv")
    parser.add_argument("--diagnoses", type=Path, default=cohort_dir / "diagnoses.csv")
    parser.add_argument("--procedures", type=Path, default=cohort_dir / "procedures.csv")
    parser.add_argument("--derived-dir", type=Path, default=derived_dir)
    parser.add_argument("--results-dir", type=Path, default=REPO_ROOT / "results" / "drg_grouper_analysis")
    parser.add_argument("--ms-drg-table", type=Path, default=REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
    parser.add_argument("--grouper-reference", type=Path, default=REPO_ROOT / "reference" / "cms-grouper-v43")
    parser.add_argument("--limit", type=int, help="Group only the first N cohort admissions (smoke testing).")
    parser.add_argument("--skip-prepare", action="store_true", help="Reuse an existing claims_input.tsv.")
    parser.add_argument("--skip-group", action="store_true", help="Reuse an existing grouper_output.tsv.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.limit is not None and args.limit <= 0:
        raise SystemExit("--limit must be a positive integer")
    args.derived_dir.mkdir(parents=True, exist_ok=True)
    input_path = args.derived_dir / "claims_input.tsv"
    output_path = args.derived_dir / "grouper_output.tsv"
    classes_dir = args.derived_dir / "classes"
    preparation: dict[str, int] = {}

    if not args.skip_prepare:
        preparation = prepare_claims(
            args.admissions,
            args.diagnoses,
            args.procedures,
            input_path,
            limit=args.limit,
        )
        print(
            f"Prepared {preparation['claims']:,} claims, "
            f"{preparation['secondary_diagnoses']:,} secondary diagnoses, and "
            f"{preparation['procedures']:,} procedures."
        )
    elif not input_path.exists():
        raise SystemExit(f"Missing prepared input: {input_path}")

    if not args.skip_group:
        java_source = REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java"
        library_dir = args.grouper_reference / "lib"
        compile_adapter(java_source, classes_dir, library_dir)
        run_grouper(classes_dir, library_dir, input_path, output_path)
    elif not output_path.exists():
        raise SystemExit(f"Missing grouper output: {output_path}")

    summary = analyze_outputs(
        output_path,
        args.admissions,
        args.ms_drg_table,
        args.results_dir,
        preparation=preparation,
    )
    stats = summary["relative_weight_statistics"]
    print(
        f"Analyzed {summary['claims_submitted']:,} claims; "
        f"{summary['claims_ok']:,} returned OK and {stats['n']:,} matched Table 5 weights."
    )
    print(
        f"Relative weight: min {stats['minimum']:.4f}, max {stats['maximum']:.4f}, "
        f"mean {stats['mean']:.4f}, variance {stats['population_variance']:.4f}."
    )
    print(f"Aggregate results: {args.results_dir}")


if __name__ == "__main__":
    main()
