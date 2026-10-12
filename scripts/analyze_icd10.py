#!/usr/bin/env python3
"""Run the aggregate ICD-10-CM analysis against local MIMIC-IV files."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import analyze  # noqa: E402


def parse_args() -> argparse.Namespace:
    default_hosp = REPO_ROOT.parent / "mimic4" / "hosp"
    default_notes = REPO_ROOT.parent / "mimic4-notes" / "note" / "discharge.csv.gz"
    parser = argparse.ArgumentParser(
        description="Create aggregate ICD-10-CM clusters, candidate pairs, and figures."
    )
    parser.add_argument("--diagnoses", type=Path, default=default_hosp / "diagnoses_icd.csv.gz")
    parser.add_argument("--dictionary", type=Path, default=default_hosp / "d_icd_diagnoses.csv.gz")
    parser.add_argument("--drgcodes", type=Path, default=default_hosp / "drgcodes.csv.gz")
    parser.add_argument("--discharge-notes", type=Path, default=default_notes)
    parser.add_argument(
        "--all-admissions",
        action="store_true",
        help="Do not restrict the analysis to admissions with a discharge summary.",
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
    parser.add_argument("--cross-minimum-principal-count", type=int, default=25)
    parser.add_argument("--cross-minimum-secondary-count", type=int, default=100)
    parser.add_argument("--cross-minimum-pair-count", type=int, default=10)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    paths = [args.diagnoses, args.dictionary, args.drgcodes]
    if not args.all_admissions:
        paths.append(args.discharge_notes)
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise SystemExit("Missing input file(s): " + ", ".join(missing))

    metadata = analyze(
        diagnoses_path=args.diagnoses,
        dictionary_path=args.dictionary,
        drgcodes_path=args.drgcodes,
        discharge_notes_path=None if args.all_admissions else args.discharge_notes,
        output_dir=args.output,
        lexical_cluster_threshold=args.cluster_threshold,
        candidate_lexical_threshold=args.candidate_threshold,
        minimum_principal_count=args.minimum_principal_count,
        candidate_limit=args.candidate_limit,
        cross_minimum_principal_count=args.cross_minimum_principal_count,
        cross_minimum_secondary_count=args.cross_minimum_secondary_count,
        cross_minimum_pair_count=args.cross_minimum_pair_count,
    )
    counts = metadata["counts"]
    print(f"Wrote aggregate analysis to {args.output}")
    print(
        f"{counts['unique_codes']:,} codes, {metadata['similarity_clusters']:,} clusters, "
        f"{metadata['candidate_pairs_written']:,} within-category pairs, "
        f"{metadata['cross_category']['reported_code_pairs']:,} cross-category associations"
    )


if __name__ == "__main__":
    main()
