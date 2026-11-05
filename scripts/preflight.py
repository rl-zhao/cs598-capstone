#!/usr/bin/env python3
"""Check that this machine has the pinned inputs; makes no Lumen requests.

By default checks everything pinned: the MIMIC-IV 2.2 source files, the CMS
reference files, every prompt condition, and every recorded sample size. With
--limit and/or --prompt (or --prompt-file) it checks only that run's configuration,
exactly as scripts/run_pipeline.py does before its first request. Prints file names,
statuses and short hashes only. Exits 1 if any check does not match.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from evaluation.drg_pilot import load_samples  # noqa: E402
from evaluation.preflight import (  # noqa: E402
    Check, display_path, harness_checks, pinned_harnesses, print_report, prompt_checks, recorded_sample_sizes,
    sample_checks, sample_fingerprints, source_checks,
)
from llm.prompts import PROMPTS  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="Check only the first N admissions (default: every recorded size).")
    parser.add_argument("--prompt", choices=sorted(PROMPTS), help="Check only this prompt condition.")
    parser.add_argument("--prompt-file", type=Path, help="Check this prompt file; its stem names the condition.")
    parser.add_argument("--input", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--mimic-root", type=Path, default=REPO_ROOT.parent,
                        help="Folder containing mimic4/ and mimic4-notes/.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.prompt_file:
        prompts = {args.prompt_file.stem: args.prompt_file.read_text(encoding="utf-8").strip()}
    elif args.prompt:
        prompts = {args.prompt: PROMPTS[args.prompt]}
    else:
        prompts = dict(PROMPTS)
    sizes = [args.limit] if args.limit else recorded_sample_sizes(REPO_ROOT)

    checks = source_checks(REPO_ROOT, args.mimic_root) + prompt_checks(REPO_ROOT, prompts)
    for size in sizes:
        try:
            samples = load_samples(args.input, args.references, size)
        except (OSError, ValueError) as error:
            # Build the sample with notebooks/llm_sample.ipynb first; no record content is shown.
            sources = f"{display_path(args.input, REPO_ROOT)}, {display_path(args.references, REPO_ROOT)}"
            checks.append(Check("Sample", f"first {size} from {sources}", "MISSING", type(error).__name__))
            continue
        checks += sample_checks(REPO_ROOT, samples, args.input, args.references)
    checks += harness_checks(
        REPO_ROOT, DERIVED_ROOT / "llm_eval" / "harness", sorted(pinned_harnesses(REPO_ROOT)),
        lambda n: sample_fingerprints(load_samples(args.input, args.references, n))["inputs"],
    )
    return 0 if print_report(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
