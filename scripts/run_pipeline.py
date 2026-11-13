#!/usr/bin/env python3
"""End-to-end run: LLM coding on Lumen -> CMS V43 grouping -> comparison with MIMIC.

Codes the first N admissions of the interleaved LLM sample with a chosen model and
prompt condition, groups the codes with the official CMS grouper (unrecognized
codes removed), regroups MIMIC's reference codes with the same settings, and writes
aggregate results. Each admission gets one original request per run; truncated
responses may get bounded retries. Resumes use the ledger, and failed requests
are not retried unless --server-error-retries opts in for HTTP 5xx errors. A preflight first checks the SHA-256 of the source data, CMS
tables, prompt and sample and stops before any request if one does not match.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_ms_drg_table  # noqa: E402
from evaluation.code_validation import CodeValidator, load_order_file  # noqa: E402
from evaluation.preflight import harness_checks, print_report, run_preflight, sample_fingerprints, sha256_text  # noqa: E402
from harness.code_tree import CodeTree  # noqa: E402
from harness.store import load_harness  # noqa: E402
from evaluation.drg_pilot import (  # noqa: E402
    MAX_ATTEMPTS, CoinBudget, LumenAccountStop, RunConfigurationError, bind_rerun, bind_retry, bind_run,
    bind_server_retry, evaluate, generate, load_samples, merge_reruns, merge_retries, merge_server_retries,
    pending_reruns, pending_retries, pending_server_retries, read_events, read_reruns, read_retries,
    read_server_retries, require_private_directory, rerun_invalid_principal, rerun_usage, retry_cut_off,
    retry_server_errors, retry_usage, run_lock, server_retry_usage, usage_totals, write_reports,
    bind_transport_retry, merge_transport_retries, pending_transport_retries, read_transport_retries,
    retry_transport_failures, transport_retry_usage,
)
from evaluation.grouper_feedback import (  # noqa: E402
    FEEDBACK_VERSION, bind_feedback, draft_feedback, draft_to_final, feedback_usage, merge_feedback,
    pending_feedback, read_feedback, request_feedback,
)
from grouper.cms import compile_adapter  # noqa: E402
from llm.prompts import PROMPTS  # noqa: E402
from llm.inference_options import (  # noqa: E402
    REASONING_OPTIONS, request_kwargs, resolve_inference_settings, retry_settings,
)


# Measured on the 50-admission GLM-5.3 neutral run (Lumen totals): about 6,830 tokens per admission.
TOKENS_PER_ADMISSION = 6_830


def parsing_stats(outcomes: dict) -> dict:
    """Parser version, and completed answers only the tolerant fallback could read (re-parsed from raw text)."""
    from llm.response_parsing import PARSER_VERSION, recovered_by_parser

    results = [(o or {}).get("result") or {} for o in outcomes.values()]
    return {"parser": PARSER_VERSION, "recovered_by_tolerant_parser": sum(
        recovered_by_parser(r) for r in results if r.get("finish_reason") == "stop")}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="glm-5.3", help="Lumen model id.")
    parser.add_argument("--prompt", default="neutral", choices=sorted(PROMPTS), help="Prompt condition from src/llm/prompts.py.")
    parser.add_argument("--prompt-file", type=Path,
                        help="Use this file as the system prompt instead (must keep the JSON schema); its stem names the condition.")
    parser.add_argument("--reasoning", default="auto", choices=["auto", *sorted(REASONING_OPTIONS)],
                        help="Preset: auto uses glm-low for GLM-5.3, none for other models. "
                             "Legacy none means no preset options, NOT thinking disabled.")
    parser.add_argument("--reasoning-effort", metavar="LEVEL_OR_INT",
                        help="Override effort: GLM low/high/max; DeepSeek low/medium/high/max or integer 1-100 "
                             "if supported by Lumen. default omits effort. No automatic backend fallback.")
    parser.add_argument("--reasoning-effort-location", choices=["request", "chat-template"], default="request",
                        help="Send explicit effort at request top level (default) or in chat_template_kwargs.")
    parser.add_argument("--thinking", choices=["default", "enabled", "disabled"],
                        help="Explicit request-level thinking.type toggle; default omits it. "
                             "Backend-dependent; GLM-5.3 cannot disable thinking.")
    parser.add_argument("--clear-thinking", action=argparse.BooleanOptionalAction, default=None,
                        help="GLM: pass clear_thinking true/false in chat_template_kwargs; omitted by default.")
    parser.add_argument("--enable-thinking", action=argparse.BooleanOptionalAction, default=None,
                        help="Nemotron/Qwen-style templates: pass enable_thinking true/false in chat_template_kwargs; "
                             "omitted by default (server default).")
    parser.add_argument("--temperature", type=float, default=0, help="Sampling temperature, 0-2 (legacy default: 0).")
    parser.add_argument("--top-p", type=float, help="Nucleus sampling, greater than 0 and at most 1; omitted by default.")
    parser.add_argument("--presence-penalty", type=float,
                        help="Presence penalty (-2 to 2), sent in extra_body; omitted by default.")
    parser.add_argument("--top-k", type=int, help="Positive top-k, sent in extra_body; requires backend support.")
    parser.add_argument("--seed", type=int, help="Optional sampling seed (0-4294967295); backend determinism is not guaranteed.")
    parser.add_argument("--show-request-settings", action="store_true",
                        help="Print resolved inference settings and exit: no data, key, grouper, preflight, or API access.")
    parser.add_argument("--limit", type=int, default=50, help="Code the first N admissions in sample_order.")
    parser.add_argument("--harness", help="Pre-generated code-reference harness in ../data/derived/llm_eval/harness/.")
    parser.add_argument("--max-tokens", type=int, default=8000,
                        help="Output cap per response, including reasoning (default: 8000). Tune against truncation and cost.")
    parser.add_argument("--max-coins", type=float,
                        help="Stop before a request that could take this invocation's spend past this many coins "
                             "(estimated from configs/model_prices.json). Rerun the same command to continue.")
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS,
                        help="Attempts per admission when a response is cut off at the cap (original + retries, "
                             "same settings; 1 = no retries). Pinned per run in retry_manifest.json.")
    parser.add_argument("--server-error-retries", type=int, default=0, metavar="N",
                        help="Opt-in: re-send an original request that failed with HTTP 500/502/503/504 up to N "
                             "times (paid requests; same prompt and settings; pinned in server_retry_manifest.json). "
                             "Default 0: failed requests are never re-sent. Use the same N for every condition.")
    parser.add_argument("--transport-retries", type=int, default=0, metavar="N",
                        help="Opt-in: re-send an original request whose answer never arrived (timeout, lost "
                             "connection, or a crash or shutdown mid-request) up to N times (paid; Lumen may have "
                             "charged the lost answer; pinned in transport_retry_manifest.json). Default 0.")
    parser.add_argument("--retry-max-tokens", type=int,
                        help="Output cap for retries (default: --max-tokens).")
    parser.add_argument("--rerun-invalid-principal", metavar="CONDITION", choices=sorted(PROMPTS),
                        help="Re-request, once, each admission whose answer has an invalid principal diagnosis, "
                             "with this prompt condition (paid requests; pinned in rerun_manifest.json).")
    parser.add_argument("--grouper-feedback", action="store_true",
                        help="Exploratory arm: after each draft, show the model the MS-DRG and weight the CMS grouper "
                             "gives its own codes and ask for its final coding (one extra paid request per admission; "
                             "pinned in feedback_manifest.json). Drafts are scored in <run>/draft. Not a locked condition.")
    parser.add_argument("--run-name", help="Default: <model>__<condition>__first<N>__s<sample fingerprint>.")
    parser.add_argument("--input", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--env-file", type=Path, default=REPO_ROOT / ".env")
    parser.add_argument("--mimic-root", type=Path, default=REPO_ROOT.parent,
                        help="Folder containing mimic4/ and mimic4-notes/ (for the preflight checksums).")
    parser.add_argument("--timeout", type=float, default=240.0, help="Seconds per request.")
    parser.add_argument("--group-only", action="store_true", help="Reuse saved responses; make no Lumen requests.")
    args = parser.parse_args(argv)
    try:
        for name in ("limit", "max_tokens", "max_attempts", "retry_max_tokens"):
            value = getattr(args, name)
            if value is not None and value < 1:
                raise ValueError(f"--{name.replace('_', '-')} must be positive")
        if args.server_error_retries < 0:
            raise ValueError("--server-error-retries must be 0 or more")
        if args.transport_retries < 0:
            raise ValueError("--transport-retries must be 0 or more")
        if args.grouper_feedback and args.rerun_invalid_principal:
            raise ValueError("--grouper-feedback cannot be combined with --rerun-invalid-principal")
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise ValueError("--timeout must be finite and positive")
        args.coin_budget = None
        if args.max_coins is not None:
            if not math.isfinite(args.max_coins) or args.max_coins <= 0:
                raise ValueError("--max-coins must be finite and positive")
            prices = json.loads((REPO_ROOT / "configs" / "model_prices.json").read_text(encoding="utf-8"))["models"]
            if args.model not in prices:
                raise ValueError(f"--max-coins needs a price for {args.model} in configs/model_prices.json")
            args.coin_budget = CoinBudget(args.max_coins, *prices[args.model])
        args.inference_settings = resolve_inference_settings(
            args.model, reasoning=args.reasoning, reasoning_effort=args.reasoning_effort,
            reasoning_effort_location=args.reasoning_effort_location, thinking=args.thinking,
            clear_thinking=args.clear_thinking, enable_thinking=args.enable_thinking, temperature=args.temperature,
            top_p=args.top_p, top_k=args.top_k, presence_penalty=args.presence_penalty, seed=args.seed,
        )
    except ValueError as error:
        parser.error(str(error))  # configuration errors only; no clinical files or keys have been read
    return args


def main() -> None:
    args = parse_args()
    budget = args.coin_budget

    def within_budget(call, system_prompt, max_tokens):
        return budget.guard(call, system_prompt, max_tokens) if budget else call

    settings = args.inference_settings
    retry_max_tokens = args.retry_max_tokens or args.max_tokens
    if args.show_request_settings:
        print(json.dumps({
            "model": args.model, "settings": settings,
            "original_request_options": request_kwargs(settings, args.max_tokens),
            "retry_request_options": request_kwargs(settings, retry_max_tokens),
            "max_attempts": args.max_attempts, "server_error_retries": args.server_error_retries,
            "transport_retries": args.transport_retries,
            "timeout_seconds": args.timeout, "grouper_feedback": args.grouper_feedback,
            "note": "Requested controls only; backend support/effective values are not verified. No requests sent.",
        }, indent=2))
        return
    if args.prompt_file:
        condition = args.prompt_file.stem
        prompt = args.prompt_file.read_text(encoding="utf-8").strip()
    else:
        condition, prompt = args.prompt, PROMPTS[args.prompt]
    # The sample fingerprint in the name keeps runs on different samples apart.
    samples = load_samples(args.input, args.references, args.limit)
    sample_tag = sample_fingerprints(samples)["inputs"][:8]
    harness_root = DERIVED_ROOT / "llm_eval" / "harness"
    code_harness = None
    if args.harness:
        if not (harness_root / args.harness).is_dir():
            raise RunConfigurationError(f"Harness {args.harness} not found in {harness_root}.")
        code_harness = load_harness(
            harness_root / args.harness, CodeTree.from_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt"),
        )
        if any(s["input_record"]["sample_id"] not in code_harness.references for s in samples):
            raise RunConfigurationError(f"Harness {args.harness} does not cover the first {args.limit} admissions.")
    harness_tag = f"__h{code_harness.fingerprint[:8]}" if code_harness else ""
    run_name = args.run_name or f"{args.model}__{condition}__first{args.limit}__s{sample_tag}{harness_tag}"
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
        if code_harness:
            checks += harness_checks(
                REPO_ROOT, harness_root, [args.harness],
                lambda n: sample_fingerprints(load_samples(args.input, args.references, n))["inputs"],
            )
        if not print_report(checks):
            raise SystemExit(2)
        bind_run(
            run_dir, samples, args.model, prompt, condition=condition, budget=args.limit,
            comparison="MIMIC reference codes regrouped with CMS V43; primary measure uses MIMIC procedures",
            settings={
                **settings, "max_tokens": args.max_tokens,
                **({"grouper_feedback": FEEDBACK_VERSION} if args.grouper_feedback else {}),
                **({"harness": {"name": args.harness, "fingerprint": code_harness.fingerprint}} if code_harness else {}),
            },
        )
        # Attached after bind_run, so the manifest's sample hash does not depend on the harness.
        if code_harness:
            for sample in samples:
                sample["code_reference"] = code_harness.references[sample["input_record"]["sample_id"]]
        # Check every paid-call policy BEFORE originals, not only when a retry is reached.
        # This also pins max_attempts=1, so a resumed run cannot silently enable retries.
        if not args.group_only:
            bind_retry(run_dir, {"max_attempts": args.max_attempts, **retry_settings(settings, retry_max_tokens)})
            if args.server_error_retries:
                bind_server_retry(run_dir, args.server_error_retries, {**settings, "max_tokens": args.max_tokens})
            if args.transport_retries:
                bind_transport_retry(run_dir, args.transport_retries, {**settings, "max_tokens": args.max_tokens})
            if args.grouper_feedback:
                bind_feedback(run_dir, 1 + args.server_error_retries, {**settings, "max_tokens": args.max_tokens})
            if args.rerun_invalid_principal:
                bind_rerun(run_dir, {
                    "condition": args.rerun_invalid_principal,
                    "prompt_sha256": sha256_text(PROMPTS[args.rerun_invalid_principal]),
                    **retry_settings(settings, retry_max_tokens),
                })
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
                    within_budget(lambda record: code_encounter(
                        record, max_retries=1, model=args.model, client=client,
                        system_prompt=prompt, **request_kwargs(settings, args.max_tokens),
                    ), prompt, args.max_tokens),
                    args.limit,
                )
            finally:
                client.close()

        # Opt-in: originals whose answer never arrived are re-sent with the original settings, then server errors.
        originals = outcomes
        attempts, _ = read_events(run_dir, args.limit)
        if not args.group_only and args.transport_retries:
            to_resend = pending_transport_retries(samples, attempts, originals, run_dir, args.transport_retries)
            if to_resend:
                print(f"Up to {to_resend} retry requests for lost requests (timeouts, lost connections).", flush=True)
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    retry_transport_failures(
                        samples, run_dir, attempts, originals,
                        within_budget(lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client,
                            system_prompt=prompt, **request_kwargs(settings, args.max_tokens),
                        ), prompt, args.max_tokens),
                        args.transport_retries,
                    )
                finally:
                    client.close()
        _, transport_retries = read_transport_retries(run_dir)
        after_transport, transport_stats = merge_transport_retries(attempts, originals, transport_retries)
        if not args.group_only and args.server_error_retries:
            to_resend = pending_server_retries(samples, after_transport, run_dir, args.server_error_retries)
            if to_resend:
                print(f"Up to {to_resend} retry requests for server errors.", flush=True)
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    retry_server_errors(
                        samples, run_dir, after_transport,
                        within_budget(lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client,
                            system_prompt=prompt, **request_kwargs(settings, args.max_tokens),
                        ), prompt, args.max_tokens),
                        args.server_error_retries,
                    )
                finally:
                    client.close()
        _, server_retries = read_server_retries(run_dir)
        outcomes, server_stats = merge_server_retries(after_transport, server_retries)

        # Automatic retries: a response cut off at the cap is retried with the
        # run's own settings until one completes or --max-attempts is reached.
        if not args.group_only and args.max_attempts > 1:
            to_retry = pending_retries(samples, outcomes, run_dir, args.max_attempts)
            if to_retry:
                print(f"Up to {to_retry} retry requests for cut-off responses.", flush=True)
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    retry_cut_off(
                        samples, run_dir, outcomes,
                        within_budget(lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client, system_prompt=prompt,
                            **request_kwargs(settings, retry_max_tokens),
                        ), prompt, retry_max_tokens),
                        args.max_attempts,
                    )
                finally:
                    client.close()
        _, retries = read_retries(run_dir)
        merged, retry_stats = merge_retries(outcomes, retries)
        ms_drgs, _ = load_ms_drg_table(REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
        weights = {drg: item.weight for drg, item in ms_drgs.items()}

        # Exploratory grouper feedback arm: score the drafts (in <run>/draft), show each completed draft its
        # MS-DRG and weight from the model's own codes, and use the answer as the final coding.
        feedback, feedback_stats, draft_report = {}, None, None
        if args.grouper_feedback:
            draft_dir = run_dir / "draft"
            draft_dir.mkdir(exist_ok=True)
            draft_report = evaluate(
                samples, merged, draft_dir, classes_dir, library_dir, weights, args.model, condition,
                retried=set(retries) | set(server_retries) | set(transport_retries),
            )
            messages = draft_feedback(samples, draft_dir, weights)
            to_send = pending_feedback(samples, messages, run_dir, 1 + args.server_error_retries)
            print(f"{len(messages)} drafts get grouper feedback; {to_send} feedback requests to send.", flush=True)
            if to_send and not args.group_only:
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    request_feedback(
                        samples, run_dir, merged, messages,
                        within_budget(lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client,
                            system_prompt=prompt, **request_kwargs(settings, args.max_tokens),
                        ), prompt, args.max_tokens),
                        1 + args.server_error_retries,
                    )
                finally:
                    client.close()
            _, feedback, _ = read_feedback(run_dir)
            drafts = merged
            merged, feedback_stats = merge_feedback(drafts, feedback, messages)

        # Optional reruns: an answer whose principal diagnosis is not a valid FY 2026 code makes the
        # claim ungroupable, so it is re-requested once with the given (revised) prompt.
        validator = CodeValidator(load_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt"), {})
        rerun_condition = None
        if args.rerun_invalid_principal:
            rerun_condition = args.rerun_invalid_principal
            rerun_prompt = PROMPTS[rerun_condition]
            todo = pending_reruns(samples, merged, run_dir, validator)
            print(f"{len(todo)} invalid-principal answers to re-request with prompt '{rerun_condition}'.", flush=True)
            if todo and not args.group_only:
                from llm.lumen_client import code_encounter, get_client

                client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
                try:
                    rerun_invalid_principal(
                        samples, run_dir, merged, validator,
                        within_budget(lambda record: code_encounter(
                            record, max_retries=1, model=args.model, client=client, system_prompt=rerun_prompt,
                            **request_kwargs(settings, retry_max_tokens),
                        ), rerun_prompt, retry_max_tokens),
                    )
                finally:
                    client.close()
        _, reruns = read_reruns(run_dir)
        rerun_policy = run_dir / "rerun_manifest.json"
        if rerun_policy.exists():
            rerun_condition = json.loads(rerun_policy.read_text(encoding="utf-8"))["condition"]
        scored, rerun_stats = merge_reruns(merged, reruns, validator)

        rows, summary, model_procedure_rows = evaluate(
            samples, scored, run_dir, classes_dir, library_dir, weights, args.model, condition,
            retried=set(retries) | set(server_retries) | set(transport_retries), reran=set(reruns),
        )
        from evaluation.quote_audit import audit_quotes
        summary["evidence_quote_audit"] = audit_quotes(samples, scored)
        summary["response_parsing"] = parsing_stats(scored)
        # Token usage counts every paid response: originals and retries.
        draft_parts = (usage_totals(originals), transport_retry_usage(transport_retries),
                       server_retry_usage(server_retries), retry_usage(retries))
        parts = (*draft_parts, rerun_usage(reruns), feedback_usage(feedback))
        summary["token_usage"] = {key: sum(part[key] for part in parts) for key in parts[0]}
        if reruns:
            summary["reruns"] = {**rerun_stats, "condition": rerun_condition}
        policy_path = run_dir / "retry_manifest.json"
        if policy_path.exists():
            retry_stats["max_attempts"] = json.loads(policy_path.read_text(encoding="utf-8"))["max_attempts"]
        summary["retries"] = retry_stats
        server_policy = run_dir / "server_retry_manifest.json"
        if server_policy.exists():
            server_stats["max_server_retries"] = json.loads(server_policy.read_text(encoding="utf-8"))["max_server_retries"]
            summary["server_retries"] = server_stats
        transport_policy = run_dir / "transport_retry_manifest.json"
        if transport_policy.exists():
            transport_stats["max_transport_retries"] = json.loads(
                transport_policy.read_text(encoding="utf-8"))["max_transport_retries"]
            summary["transport_retries"] = transport_stats
        attempts, _ = read_events(run_dir, args.limit)
        summary["request_attempts"] = len(attempts)
        summary["run_name"] = run_name
        if code_harness:
            summary["harness"] = {"name": args.harness, "fingerprint": code_harness.fingerprint}
        summary["inference_settings"] = {**settings, "max_tokens": args.max_tokens}
        summary["retry_max_tokens"] = retry_max_tokens
        if draft_report:
            draft_rows, draft_summary, draft_model_procedure_rows = draft_report
            summary["grouper_feedback"] = {"version": FEEDBACK_VERSION, **feedback_stats,
                                           "draft_to_final": draft_to_final(draft_rows, rows)}
            # The drafts as a pseudo-run, so analyze_paired_runs.py can pair "<run>/draft" with "<run>".
            manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
            (draft_dir / "manifest.json").write_text(json.dumps({**manifest, "stage": "draft"}, indent=2) + "\n",
                                                     encoding="utf-8", newline="\n")
            for name in ("retry_manifest.json", "server_retry_manifest.json", "transport_retry_manifest.json"):
                if (run_dir / name).exists():
                    (draft_dir / name).write_text((run_dir / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
            draft_summary.update({
                "evidence_quote_audit": audit_quotes(samples, drafts),
                "response_parsing": parsing_stats(drafts),
                "token_usage": {key: sum(part[key] for part in draft_parts) for key in draft_parts[0]},
                "retries": retry_stats, "request_attempts": summary["request_attempts"],
                "run_name": f"{run_name}/draft", "inference_settings": summary["inference_settings"],
                "retry_max_tokens": retry_max_tokens,
                **({"server_retries": summary["server_retries"]} if "server_retries" in summary else {}),
            })
            write_reports(
                draft_dir, results_dir / "draft", draft_rows, draft_summary, draft_model_procedure_rows,
                title=f"LLM coding run: {args.limit} admissions (drafts, before grouper feedback)",
            )
        write_reports(
            run_dir, results_dir, rows, summary, model_procedure_rows,
            title=f"LLM coding run: {args.limit} admissions" + (" (final, after grouper feedback)" if draft_report else ""),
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
        if budget:
            print(f"Spent about {budget.spent:.2f} of {budget.limit:.2f} coins this session ({budget.requests} requests).")
        print(f"Aggregate report: {results_dir / 'README.md'}")


if __name__ == "__main__":
    try:
        main()
    except RunConfigurationError as error:
        print(f"Run stopped: {error} No requests were sent by this invocation.", file=sys.stderr)
        sys.exit(1)
    except LumenAccountStop as error:
        # Expected on long runs: the 10-coin balance runs out and refills over time.
        print(f"Run paused: {error} Use --group-only for a report on what has finished so far.", file=sys.stderr)
        sys.exit(3)
    except Exception as error:
        # Keep record contents, identifiers, API response bodies, and keys out of logs.
        print(f"Run stopped ({type(error).__name__}). No automatic retry was performed.", file=sys.stderr)
        sys.exit(1)
