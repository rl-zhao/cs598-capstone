#!/usr/bin/env python3
"""Build the stratified LLM coding sample (model inputs + reference answers)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.llm_dataset import (  # noqa: E402
    STRATA,
    build_candidates,
    iter_split_rows,
    load_admission_context,
    select_sample,
    summarize_sample,
    write_sample,
)
from data.icd10_analysis import load_cc_mcc, load_ms_drg_table  # noqa: E402


def parse_args() -> argparse.Namespace:
    cohort_dir = REPO_ROOT.parent / "data" / "derived" / "mimic4_icd10_upcoding"
    reference_dir = REPO_ROOT / "reference"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=cohort_dir / "dataset.csv",
                        help="dataset.csv written by notebooks/mimic_iv_icd10_upcoding_dataproc.ipynb.")
    parser.add_argument("--admissions", type=Path, default=cohort_dir / "admissions.csv")
    parser.add_argument("--ms-drg-table", type=Path, default=reference_dir / "CMS-1833-F Table 5.xlsx")
    parser.add_argument("--mcc-list", type=Path,
                        default=reference_dir / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt")
    parser.add_argument("--cc-list", type=Path,
                        default=reference_dir / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT.parent / "data" / "derived" / "llm_eval",
                        help="Row-level output: keep outside the repository.")
    parser.add_argument("--split", default="test", choices=("train", "val", "test"))
    parser.add_argument("--per-stratum", type=int, default=100,
                        help=f"Admissions per stratum ({', '.join(STRATA)}).")
    parser.add_argument("--family-cap", type=int, default=5,
                        help="At most this many admissions per DRG family within a stratum.")
    parser.add_argument("--max-note-chars", type=int, default=30000,
                        help="Skip longer discharge notes (cost control); 0 keeps all.")
    parser.add_argument("--seed", type=int, default=598)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    paths = [args.dataset, args.admissions, args.ms_drg_table, args.mcc_list, args.cc_list]
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise SystemExit("Missing input file(s): " + ", ".join(missing))
    if REPO_ROOT in args.output_dir.resolve().parents:
        raise SystemExit("--output-dir is inside the repository; row-level MIMIC data must stay outside it.")

    ms_drgs, _ = load_ms_drg_table(args.ms_drg_table)
    cc_mcc, _ = load_cc_mcc(args.mcc_list, args.cc_list)
    context = load_admission_context(args.admissions, args.split)
    candidates, excluded = build_candidates(
        iter_split_rows(args.dataset, args.split), context, ms_drgs, cc_mcc,
        max_note_chars=args.max_note_chars or None,
    )
    sample = select_sample(candidates, per_stratum=args.per_stratum, family_cap=args.family_cap, seed=args.seed)
    inputs_path, references_path = write_sample(sample, args.output_dir)

    parameters = {
        "split": args.split,
        "per_stratum": args.per_stratum,
        "family_cap": args.family_cap,
        "max_note_chars": args.max_note_chars,
        "seed": args.seed,
        "cc_exclusions_applied": False,
        "tables": [path.name for path in paths[2:]],
    }
    summary = summarize_sample(candidates, sample, excluded, parameters)
    (args.output_dir / "sample_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(f"Wrote {len(sample):,} records to {inputs_path} and {references_path}")
    print(f"Eligible: {summary['eligible_by_stratum']}; excluded: {summary['excluded']}")
    print(f"Sample by stratum: {summary['sample_by_stratum']}")
    print(f"~{summary['approx_input_tokens_per_record']:,} input tokens per record")


if __name__ == "__main__":
    main()
