#!/usr/bin/env python3
"""Generate a harness: the ICD-10-CM reference list shown to the model for each sampled admission.

Selectors read only each admission's note, never MIMIC's codes. Generate once, pin with --pin, and
pass the folder to teammates by encrypted drive or end-to-end encrypted transfer. They place it in
../data/derived/llm_eval/harness/<name>/ and run scripts/preflight.py to confirm it matches.
Prints aggregate counts only.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from evaluation.drg_pilot import load_samples  # noqa: E402
from evaluation.preflight import sample_fingerprints  # noqa: E402
from harness.code_tree import CodeTree, estimate_tokens  # noqa: E402
from harness.selectors import KeywordSelector, MedJevSelector  # noqa: E402
from harness.store import pin, write_harness  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True, help="Harness name, e.g. keyword_8k or medjev_8k.")
    parser.add_argument("--selector", choices=["keyword", "medjev"], default="keyword")
    parser.add_argument("--checkpoint", help="Trained MedJev checkpoint folder (required with --selector medjev).")
    parser.add_argument("--limit", type=int, default=500, help="Build for the first N sampled admissions.")
    parser.add_argument("--max-tokens", type=int, default=8000, help="Approximate reference-text budget per admission.")
    parser.add_argument("--input", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl",
                        help="Used only to confirm the sample lines up; selectors never see it.")
    parser.add_argument("--pin", action="store_true", help="Record the fingerprint in configs/harness_fingerprints.json.")
    args = parser.parse_args()
    if args.selector == "medjev" and not args.checkpoint:
        parser.error("--selector medjev needs --checkpoint")

    tree = CodeTree.from_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt")
    samples = load_samples(args.input, args.references, args.limit)
    selector = (
        MedJevSelector(tree, args.checkpoint, args.max_tokens) if args.selector == "medjev"
        else KeywordSelector(tree, args.max_tokens)
    )
    selections = {}
    for index, sample in enumerate(samples, 1):
        record = sample["input_record"]
        selections[record["sample_id"]] = selector.select(record["input"]["discharge_summary"])
        if index % 50 == 0:
            print(f"{index}/{len(samples)} admissions selected.", flush=True)

    directory = DERIVED_ROOT / "llm_eval" / "harness" / args.name
    harness = write_harness(
        directory, args.name, selections, tree, sample_fingerprints(samples)["inputs"], selector.name, selector.settings,
    )
    sizes = sorted(estimate_tokens(text) for text in harness.references.values())
    groups = [len(value) for value in selections.values()]
    print(f"Harness {args.name}: {len(selections)} admissions, median {statistics.median(groups):.0f} groups; "
          f"reference tokens median {statistics.median(sizes):.0f}, max {sizes[-1]}.")
    print(f"Fingerprint: {harness.fingerprint}")
    if args.pin:
        pin(REPO_ROOT, harness, len(selections), selector.name)
        print("Pinned in configs/harness_fingerprints.json; commit that file, not the harness folder.")


if __name__ == "__main__":
    main()
