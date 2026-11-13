#!/usr/bin/env python3
"""Build a stratified pilot sample from the VALIDATION split, for developing prompts off the test sample.

Same selection as notebooks/llm_sample.ipynb (V43-groupable LLM-pool admissions with a discharge status,
notes up to 30,000 characters, interleaved strata, at most 5 per DRG family per stratum, seed 598), with
SPLIT = "val". Row-level output goes to ../data/derived/llm_eval/val_pilot/; prints aggregate counts and the
fingerprints to pin in configs/sample_fingerprints.json as "val_pilot/first<N>". Makes no Lumen requests.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc, load_ms_drg_table  # noqa: E402
from data.llm_dataset import (  # noqa: E402
    build_candidates, iter_split_rows, load_v43_groupable, select_sample, summarize_sample, write_sample,
)
from evaluation.drg_pilot import load_samples  # noqa: E402
from evaluation.preflight import sample_fingerprints, sample_key  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--per-stratum", type=int, default=20, help="Admissions per stratum (5 strata).")
    parser.add_argument("--seed", type=int, default=598)
    parser.add_argument("--output", type=Path, default=DERIVED_ROOT / "llm_eval" / "val_pilot")
    parser.add_argument("--fingerprint-sizes", type=int, nargs="+", default=[50, 100])
    args = parser.parse_args()

    reference = REPO_ROOT / "reference"
    ms_drgs, _ = load_ms_drg_table(reference / "CMS-1833-F Table 5.xlsx")
    cc_mcc, _ = load_cc_mcc(
        reference / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        reference / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    v43 = load_v43_groupable(DERIVED_ROOT / "cms_grouper" / "grouper_output.tsv", ms_drgs)
    candidates, excluded = build_candidates(
        iter_split_rows(DERIVED_ROOT / "mimic4_icd10_upcoding" / "dataset.csv", "val"), ms_drgs, cc_mcc,
        max_note_chars=30_000, v43_groupable=v43,
    )
    sample = select_sample(candidates, per_stratum=args.per_stratum, family_cap=5, seed=args.seed)
    inputs_path, references_path = write_sample(sample, args.output)
    parameters = {"split": "val", "per_stratum": args.per_stratum, "family_cap": 5, "max_note_chars": 30_000,
                  "seed": args.seed, "v43_groupable_only": True}
    summary = summarize_sample(candidates, sample, excluded, parameters)
    (args.output / "sample_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    pins = {}
    for size in args.fingerprint_sizes:
        if size <= len(sample):
            pins[sample_key(size, inputs_path)] = sample_fingerprints(load_samples(inputs_path, references_path, size))
    print(json.dumps({"sampled": len(sample), "candidates": len(candidates), "fingerprints": pins}, indent=2))


if __name__ == "__main__":
    main()
