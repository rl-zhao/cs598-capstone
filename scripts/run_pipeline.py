#!/usr/bin/env python3
"""End-to-end run: LLM coding on Lumen -> CMS V43 grouping -> comparison with MIMIC.

Codes the first N admissions of the interleaved LLM sample with a chosen model and
prompt condition, groups the codes with the official CMS grouper (unrecognized
codes removed), regroups MIMIC's reference codes with the same settings, and writes
aggregate results. Each admission gets at most one request per run, ever: reruns
resume from the run's ledger, and failed requests are not retried. A preflight
first checks the SHA-256 of the source data, CMS tables, prompt and sample and
stops before any request if one does not match.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_ms_drg_table  # noqa: E402
from evaluation.code_validation import CodeValidator, load_order_file  # noqa: E402
from evaluation.preflight import print_report, run_preflight, sample_fingerprints, sha256_text  # noqa: E402
from evaluation.drg_pilot import (  # noqa: E402
    MAX_ATTEMPTS, bind_rerun, bind_retry, bind_run, evaluate, generate, load_samples, merge_reruns, merge_retries,
    pending_reruns, pending_retries, read_events, read_reruns, read_retries, require_private_directory,
    rerun_invalid_principal, rerun_usage, retry_cut_off, retry_usage, run_lock, usage_totals, write_reports,
)
from grouper.cms import compile_adapter  # noqa: E402
from llm.prompts import PROMPTS, REASONING_OPTIONS  # noqa: E402


# Measured on the 50-admission GLM-5.3 neutral run (Lumen totals): about 6,830 tokens per admission.
TOKENS_PER_ADMISSION = 6_830


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="glm-5.3", help="Lumen model id.")
    parser.add_argument("--prompt", default="neutral", choices=sorted(PROMPTS), help="Prompt condition from src/llm/prompts.py.")
    parser.add_argument("--prompt-file", type=Path,
                        help="Use this file as the system prompt instead (must keep the JSON schema); its stem names the condition.")
    parser.add_argument("--reasoning", default="glm-low", choices=sorted(REASONING_OPTIONS),
                        help="Model-specific request options (glm-low: smallest GLM-5.3 thinking budget; none: model default).")
    parser.add_argument("--limit", type=int, default=50, help="Code the first N admissions in sample_order.")
    parser.add_argument("--max-tokens", type=int, default=8000,
                        help="Output cap per response, including reasoning. Cut-off GLM-5.3 answers were reasoning "
                             "loops with no output, so a higher cap only wastes tokens.")
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS,
                        help="Attempts per admission when a response is cut off at the cap (original + retries, "
                             "same settings; 1 = no retries). Pinned per run in retry_manifest.json.")
    parser.add_argument("--retry-max-tokens", type=int,
                        help="Output cap for retries (default: --max-tokens).")
    parser.add_argument("--rerun-invalid-principal", metavar="CONDITION", choices=sorted(PROMPTS),
                        help="Re-request, once, each admission whose answer has an invalid principal diagnosis, "
                             "with this prompt condition (paid requests; pinned in rerun_manifest.json).")
    parser.add_argument("--run-name", help="Default: <model>__<condition>__first<N>__s<sample fingerprint>.")
    parser.add_argument("--input", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--env-file", type=Path, default=REPO_ROOT / ".env")
    parser.add_argument("--mimic-root", type=Path, default=REPO_ROOT.parent,
                        help="Folder containing mimic4/ and mimic4-notes/ (for the preflight checksums).")
    parser.add_argument("--timeout", type=float, default=240.0, help="Seconds per request.")
    parser.add_argument("--group-only", action="store_true", help="Reuse saved responses; make no Lumen requests.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.prompt_file:
        condition = args.prompt_file.stem
        prompt = args.prompt_file.read_text(encoding="utf-8").strip()
    else:
        condition, prompt = args.prompt, PROMPTS[args.prompt]
    # The sample fingerprint in the name keeps runs on different samples apart.
    samples = load_samples(args.input, args.references, args.limit)
    sample_tag = sample_fingerprints(samples)["inputs"][:8]
    run_name = args.run_name or f"{args.model}__{condition}__first{args.limit}__s{sample_tag}"
    if not re.fullmatch(r"[A-Za-z0-9._-]+", run_name):
        raise ValueError("Run names may contain only letters, digits, '.', '_' and '-'")
    run_dir = require_private_directory(DERIVED_ROOT / "llm_eval" / "runs" / run_name, DERIVED_ROOT)
    results_dir = REPO_ROOT / "results" / "pipeline" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)

    with run_lock(run_dir):
        # Every run must prove it uses the pinned MIMIC files, CMS tables, prompt and sample.
        checks = run_preflight(
            REPO_ROOT, args.mimic_root, samples, condition, prompt, args.input, args.references,
        )
        if not print_report(checks):
            raise SystemExit(2)
        extra_body = REASONING_OPTIONS[args.reasoning]
        bind_run(
            run_dir, samples, args.model, prompt, condition=condition, budget=args.limit,
            comparison="MIMIC reference codes regrouped with CMS V43; primary measure uses MIMIC procedures",
            settings={"reasoning": args.reasoning, "extra_body": extra_body, "temperature": 0,
                      "max_tokens": args.max_tokens},
        )
        library_dir = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        classes_dir = run_dir / "classes"
        compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes_dir, library_dir)

        attempts, outcomes = read_events(run_dir, args.limit)
        new_requests = args.limit - len(attempts)
        if args.group_only or new_requests == 0:
            print(f"No Lumen requests: {len(attempts)}/{args.limit} already attempted.")
        else:
            print(
                f"{new_requests} new Lumen requests to {args.model} (about "
                f"{new_requests * TOKENS_PER_ADMISSION:,} tokens at the measured GLM-5.3 rate).", flush=True,
            )
            # SDK import occurs only when requests are made; library tests stay offline.
            from llm.lumen_client import code_encounter, get_client

            client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
            try:
                outcomes = generate(
                    samples, run_dir,
                    lambda record: code_encounter(
                        record, max_retries=1, model=args.model, client=client,
                        system_prompt=prompt, extra_body=extra_body, max_tokens=args.max_tokens,
                    ),
                    args.limit,
                )
            finally:
                client.close()

        # Automatic retries: a response cut off at the cap (a reasoning loop) is retried with the
        # run's own settings until one completes or --max-attempts is reached.
        retry_max_tokens = args.retry_max_tokens or args.max_tokens
        if not args.group_only and args.max_attempts > 1:
            bind_retry(run_dir, {"max_attempts": args.max_attempts, "reasoning": args.reasoning,
                                 "extra_body": extra_body, "max_tokens": retry_max_tokens})
            to_retry = pending_retries(samples, outcomes, run_dir, args.max_attempts)
            if to_retry:
                print(f"Up to {to_retry} retry requests for cut-off responses.", flush=True)
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    retry_cut_off(
                        samples, run_dir, outcomes,
                        lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client, system_prompt=prompt,
                            extra_body=extra_body, max_tokens=retry_max_tokens,
                        ),
                        args.max_attempts,
                    )
                finally:
                    client.close()
        _, retries = read_retries(run_dir)
        merged, retry_stats = merge_retries(outcomes, retries)

        # Optional reruns: an answer whose principal diagnosis is not a valid FY 2026 code makes the
        # claim ungroupable, so it is re-requested once with the given (revised) prompt.
        validator = CodeValidator(load_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt"), {})
        rerun_condition = None
        if args.rerun_invalid_principal:
            rerun_condition = args.rerun_invalid_principal
            rerun_prompt = PROMPTS[rerun_condition]
            bind_rerun(run_dir, {"condition": rerun_condition, "prompt_sha256": sha256_text(rerun_prompt),
                                 "reasoning": args.reasoning, "extra_body": extra_body, "max_tokens": retry_max_tokens})
            todo = pending_reruns(samples, merged, run_dir, validator)
            print(f"{len(todo)} invalid-principal answers to re-request with prompt '{rerun_condition}'.", flush=True)
            if todo and not args.group_only:
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    rerun_invalid_principal(
                        samples, run_dir, merged, validator,
                        lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client, system_prompt=rerun_prompt,
                            extra_body=extra_body, max_tokens=retry_max_tokens,
                        ),
                    )
                finally:
                    client.close()
        _, reruns = read_reruns(run_dir)
        rerun_policy = run_dir / "rerun_manifest.json"
        if rerun_policy.exists():
            rerun_condition = json.loads(rerun_policy.read_text(encoding="utf-8"))["condition"]
        scored, rerun_stats = merge_reruns(merged, reruns, validator)

        ms_drgs, _ = load_ms_drg_table(REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
        weights = {drg: item.weight for drg, item in ms_drgs.items()}
        rows, summary, model_procedure_rows = evaluate(
            samples, scored, run_dir, classes_dir, library_dir, weights, args.model, condition,
            retried=set(retries), reran=set(reruns),
        )
        # Token usage counts every paid response: originals and retries.
        parts = (usage_totals(outcomes), retry_usage(retries), rerun_usage(reruns))
        summary["token_usage"] = {key: sum(part[key] for part in parts) for key in parts[0]}
        if reruns:
            summary["reruns"] = {**rerun_stats, "condition": rerun_condition}
        policy_path = run_dir / "retry_manifest.json"
        if policy_path.exists():
            retry_stats["max_attempts"] = json.loads(policy_path.read_text(encoding="utf-8"))["max_attempts"]
        summary["retries"] = retry_stats
        attempts, _ = read_events(run_dir, args.limit)
        summary["request_attempts"] = len(attempts)
        summary["run_name"] = run_name
        write_reports(
            run_dir, results_dir, rows, summary, model_procedure_rows,
            title=f"LLM coding run: {args.limit} admissions",
        )
        delta = summary["weight_delta_vs_regrouped_reference"]
        secondary = summary["with_model_procedures"]
        usage = summary["token_usage"]
        print(
            f'{run_name}: {len(attempts)}/{args.limit} requests attempted; '
            f'{summary["generated_grouped_ok"]} LLM claims grouped. '
            f'Primary (MIMIC procedures): {summary["exact_matches_regrouped_reference"]}/{summary["comparable"]} '
            f'match regrouped MIMIC DRG, mean weight delta {delta["mean"]}. '
            f'Secondary (model procedures): {secondary["exact_matches_regrouped_reference"]}/{secondary["comparable"]} '
            f'match, mean weight delta {secondary["weight_delta_vs_regrouped_reference"]["mean"]}. '
            f'Tokens: {usage["total_tokens"]:,}.'
        )
        print(f"Aggregate report: {results_dir / 'README.md'}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Keep record contents, identifiers, API response bodies, and keys out of logs.
        print(f"Run stopped ({type(error).__name__}). No automatic retry was performed.", file=sys.stderr)
        sys.exit(1)
