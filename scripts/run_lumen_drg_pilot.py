#!/usr/bin/env python3
"""Make at most five GLM calls, group generated codes, and compare recorded DRGs."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from evaluation.drg_pilot import (
    bind_run, compare_drgs, generate_five, load_api_key, load_five_samples,
    prepare_generated_claims, read_events, require_private_directory, write_reports,
)
from grouper.cms import compile_adapter, run_grouper


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--run-dir", type=Path, default=DERIVED_ROOT / "llm_eval" / "glm53_base_pilot_5")
    parser.add_argument("--results-dir", type=Path, default=REPO_ROOT / "results" / "lumen_drg_pilot")
    parser.add_argument("--env-file", type=Path, default=REPO_ROOT / ".env")
    parser.add_argument("--group-only", action="store_true", help="Reuse saved generation attempts; make no Lumen requests.")
    args = parser.parse_args()
    run_dir = require_private_directory(args.run_dir, DERIVED_ROOT)
    results_dir = args.results_dir.resolve()
    if not results_dir.is_relative_to((REPO_ROOT / "results").resolve()):
        raise ValueError("Aggregate results must stay under the repository results directory")
    run_dir.mkdir(parents=True, exist_ok=True)
    lock_path = run_dir / ".run.lock"
    try:
        lock_handle = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise RuntimeError("This run is locked; check for an active process before removing a stale lock") from None
    os.close(lock_handle)
    try:
        # SDK import occurs only when this command runs; library tests stay offline.
        from llm.lumen_client import BASE_URL, MODEL, SYSTEM_PROMPT, code_encounter, get_client

        if BASE_URL != "https://lumen.ncsa.illinois.edu/v1" or MODEL != "glm-5.3":
            raise ValueError("This fixed pilot requires the approved Lumen endpoint and glm-5.3")
        samples = load_five_samples(args.input, args.references)
        bind_run(run_dir, samples, MODEL, SYSTEM_PROMPT)
        library_dir = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        classes_dir = run_dir / "classes"
        compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes_dir, library_dir)
        if args.group_only:
            _, outcomes = read_events(run_dir)
        else:
            load_api_key(args.env_file)
            # Disable both SDK-level retries and the coding client's retry loop.
            # No connection-test generation is performed: the entire budget is five.
            client = get_client().with_options(max_retries=0, timeout=240.0)
            try:
                outcomes = generate_five(
                    samples, run_dir,
                    lambda record: code_encounter(record, max_retries=1, model=MODEL, client=client),
                )
            finally:
                client.close()
        claims_path = run_dir / "generated_claims.tsv"
        grouper_path = run_dir / "generated_grouper_output.tsv"
        states = prepare_generated_claims(samples, outcomes, claims_path)
        submitted = sum(state == "submitted_to_grouper" for state in states.values())
        if submitted:
            run_grouper(classes_dir, library_dir, claims_path, grouper_path)
        rows, summary = compare_drgs(samples, states, grouper_path if submitted else None)
        attempts, _ = read_events(run_dir)
        summary["request_attempts"] = len(attempts)
        write_reports(run_dir, results_dir, rows, summary)
        print(f'Pilot: {len(attempts)} requests reserved; {summary["grouped_ok"]}/5 claims grouped; {summary["exact_matches"]} exact DRG matches; {summary["different_drgs"]} differences; {summary["not_comparable"]} not comparable.')
        print(f"Private comparison: {run_dir / 'comparison.md'}")
        print(f"Aggregate report: {results_dir / 'README.md'}")
    finally:
        lock_path.unlink()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Keep record contents, identifiers, API response bodies, and keys out of logs.
        print(f"Pilot stopped ({type(error).__name__}). No automatic rerun or request retry was performed.", file=sys.stderr)
        sys.exit(1)
