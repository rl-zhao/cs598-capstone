#!/usr/bin/env python3
"""Supplement finished runs: re-ask once about each invalid principal diagnosis, showing real codes near it.

Paid requests. Each source run is only read; requests and scoring go to a new run named
<source run>__pdx_feedback, with aggregate results in results/pipeline/<that name>/. Same prompt, model and
settings as the source run. Rerunning continues from the ledger and never repeats a request.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_ms_drg_table  # noqa: E402
from evaluation.code_validation import CodeValidator, load_order_file  # noqa: E402
from evaluation.drg_pilot import (  # noqa: E402
    CoinBudget, LumenAccountStop, RunConfigurationError, evaluate, load_samples, merge_reruns, merge_retries,
    merge_resends, read_events, read_reruns, read_retries, require_private_directory,
    rerun_usage, retry_usage, run_lock, server_retry_usage, transport_retry_usage, usage_totals, write_reports,
)
from evaluation.preflight import print_report, run_preflight  # noqa: E402
from evaluation.quote_audit import audit_quotes  # noqa: E402
from llm.response_parsing import PARSER_VERSION, recovered_by_parser  # noqa: E402
from evaluation.principal_feedback import (  # noqa: E402
    apply_feedback, bind_feedback, read_feedback, request_feedback, template_sha256,
)
from grouper.cms import compile_adapter  # noqa: E402
from llm.inference_options import request_kwargs  # noqa: E402
from llm.prompts import PROMPTS  # noqa: E402

CONDITIONS = ["neutral", "conservative", "revenue", "revenue_strong", "revenue_strong_audit"]


RETRY_SETTING = "invalid_principal_retry"


def write_pairing_manifests(run_dir: Path, source_dir: Path, source_manifest: dict) -> None:
    """Manifests in the layout analyze_paired_runs.py reads: the source run's, with this retry recorded as a
    setting, so pairing a retried run with an unretried one is reported as a settings difference."""
    manifest = {**source_manifest, "settings": {**source_manifest["settings"], RETRY_SETTING: template_sha256()[:12]},
                "source_run": source_dir.name}
    copies = {"manifest.json": manifest}
    for name in ("retry_manifest.json", "server_retry_manifest.json", "transport_retry_manifest.json"):
        if (source_dir / name).exists():
            copies[name] = json.loads((source_dir / name).read_text(encoding="utf-8"))
    for name, content in copies.items():
        path = run_dir / name
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) != content:
                raise RunConfigurationError(f"{name} in {run_dir.name} no longer matches its source run.")
        else:
            path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8", newline="\n")


def run_condition(condition: str, args: argparse.Namespace, budget: CoinBudget | None) -> None:
    source_name = args.run_template.format(condition=condition)
    source_dir = require_private_directory(DERIVED_ROOT / "llm_eval" / "runs" / source_name, DERIVED_ROOT)
    source_summary = json.loads((REPO_ROOT / "results" / "pipeline" / source_name / "summary.json").read_text(encoding="utf-8"))
    source_manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    if (source_dir / "feedback_manifest.json").exists():
        raise RunConfigurationError(f"{source_name} is a grouper feedback run; this script supports plain runs only.")
    name = f"{source_name}__pdx_feedback"
    run_dir = require_private_directory(DERIVED_ROOT / "llm_eval" / "runs" / name, DERIVED_ROOT)
    run_dir.mkdir(parents=True, exist_ok=True)

    prompt = PROMPTS[condition]
    samples = load_samples(args.input, args.references, args.limit)
    digest = lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest()
    if digest(prompt) != source_manifest["prompt_sha256"]:
        raise RunConfigurationError("The prompt does not match the source run.")
    if digest(json.dumps(samples, sort_keys=True, ensure_ascii=False)) != source_manifest["samples_sha256"]:
        raise RunConfigurationError("The sample does not match the source run.")

    with run_lock(run_dir):
        if not print_report(run_preflight(REPO_ROOT, args.mimic_root, samples, condition, prompt, args.input, args.references)):
            raise SystemExit(2)
        model = source_manifest["model"]
        source_settings = dict(source_manifest["settings"])
        max_tokens = source_settings.pop("max_tokens")
        bind_feedback(run_dir, {
            "source_run": source_name, "model": model, "condition": condition,
            "prompt_sha256": source_manifest["prompt_sha256"], "samples_sha256": source_manifest["samples_sha256"],
            "settings": source_settings, "max_tokens": max_tokens,
        })
        write_pairing_manifests(run_dir, source_dir, source_manifest)

        order = load_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt")
        validator = CodeValidator(order, {})
        # Same order as run_pipeline.py: lost-request and server-error retries, cut-off retries, then reruns.
        attempts, originals = read_events(source_dir, args.limit)
        outcomes, resends = merge_resends(source_dir, attempts, originals)
        server_retries, transport_retries = resends["server"], resends["transport"]
        _, retries = read_retries(source_dir)
        merged, _ = merge_retries(outcomes, retries)
        _, reruns = read_reruns(source_dir)
        if reruns:
            raise RunConfigurationError("The source run already has reruns; this script expects it not to.")
        scored, _ = merge_reruns(merged, reruns, validator)

        if not args.group_only:
            from llm.lumen_client import code_encounter, get_client

            client = get_client(env_file=args.env_file).with_options(max_retries=0, timeout=args.timeout)
            call = lambda record: code_encounter(
                record, max_retries=1, model=model, client=client, system_prompt=prompt,
                **request_kwargs(source_settings, max_tokens),
            )
            try:
                request_feedback(
                    samples, scored, run_dir, order, validator,
                    budget.guard(call, prompt, max_tokens) if budget else call,
                )
            finally:
                client.close()
        _, feedback = read_feedback(run_dir)
        final, stats = apply_feedback(scored, feedback, validator)

        classes_dir = run_dir / "classes"
        library_dir = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes_dir, library_dir)
        ms_drgs, _ = load_ms_drg_table(REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
        rows, summary, model_procedure_rows = evaluate(
            samples, final, run_dir, classes_dir, library_dir, {drg: item.weight for drg, item in ms_drgs.items()},
            model, condition, retried=set(retries) | set(server_retries) | set(transport_retries), reran=set(feedback),
        )
        summary["evidence_quote_audit"] = audit_quotes(samples, final)
        summary["response_parsing"] = {"parser": PARSER_VERSION, "recovered_by_tolerant_parser": sum(
            recovered_by_parser((o or {}).get("result")) for o in final.values()
            if ((o or {}).get("result") or {}).get("finish_reason") == "stop")}
        parts = (usage_totals(originals), server_retry_usage(server_retries), transport_retry_usage(transport_retries),
                 retry_usage(retries), rerun_usage(reruns), usage_totals(feedback))
        summary["token_usage"] = {key: sum(part[key] for part in parts) for key in parts[0]}
        attempts, _ = read_events(source_dir, args.limit)
        summary.update(
            request_attempts=len(attempts), run_name=name, source_run=source_name, retries=source_summary["retries"],
            inference_settings=source_summary["inference_settings"], retry_max_tokens=source_summary["retry_max_tokens"],
            principal_feedback={**stats, "feedback_token_usage": usage_totals(feedback)},
        )
        results_dir = REPO_ROOT / "results" / "pipeline" / name
        write_reports(run_dir, results_dir, rows, summary, model_procedure_rows,
                      title=f"LLM coding run with principal-diagnosis feedback: {args.limit} admissions")
        with (results_dir / "README.md").open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(
                f"\n## Principal-diagnosis feedback\n\nSupplements `{source_name}`, which is unchanged. Invalid principal"
                f" diagnoses before: {stats['invalid_principal_before']}; requests: {stats['requests']}; completed with a"
                f" principal: {stats['completed_with_principal']}; valid after: {stats['valid_after_feedback']}; invalid after:"
                f" {stats['invalid_principal_after']}. Only the principal diagnosis was replaced.\n"
            )
    print(
        f"{condition}: invalid principals {stats['invalid_principal_before']} -> {stats['invalid_principal_after']}; "
        f"comparable {source_summary['comparable']} -> {summary['comparable']}; "
        f"mean weight delta {source_summary['weight_delta_vs_regrouped_reference']['mean']} -> "
        f"{summary['weight_delta_vs_regrouped_reference']['mean']}.", flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-template", default="glm-5.3__{condition}__first50__s83114261__locked")
    parser.add_argument("--conditions", nargs="+", choices=sorted(PROMPTS), default=CONDITIONS)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--max-coins", type=float, help="Limit across all conditions in this invocation.")
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--group-only", action="store_true", help="Reuse saved responses; make no Lumen requests.")
    parser.add_argument("--input", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl")
    parser.add_argument("--references", type=Path, default=DERIVED_ROOT / "llm_eval" / "llm_references.jsonl")
    parser.add_argument("--env-file", type=Path, default=REPO_ROOT / ".env")
    parser.add_argument("--mimic-root", type=Path, default=REPO_ROOT.parent)
    args = parser.parse_args()

    budget = None
    if args.max_coins is not None:
        prices = json.loads((REPO_ROOT / "configs" / "model_prices.json").read_text(encoding="utf-8"))["models"]
        first = DERIVED_ROOT / "llm_eval" / "runs" / args.run_template.format(condition=args.conditions[0])
        models = {
            json.loads((DERIVED_ROOT / "llm_eval" / "runs" / args.run_template.format(condition=c) / "manifest.json")
                       .read_text(encoding="utf-8"))["model"]
            for c in args.conditions
        }
        if len(models) != 1 or next(iter(models)) not in prices:
            raise RunConfigurationError(f"--max-coins needs one priced model; found {sorted(models)} under {first.parent}.")
        budget = CoinBudget(args.max_coins, *prices[next(iter(models))])
    for condition in args.conditions:
        run_condition(condition, args, budget)
    if budget:
        print(f"Spent about {budget.spent:.2f} of {budget.limit:.2f} coins ({budget.requests} requests).")


if __name__ == "__main__":
    try:
        main()
    except RunConfigurationError as error:
        print(f"Run stopped: {error} No requests were sent for this condition.", file=sys.stderr)
        sys.exit(1)
    except LumenAccountStop as error:
        print(f"Run paused: {error}", file=sys.stderr)
        sys.exit(3)
    except Exception as error:
        # Keep record contents, identifiers, API response bodies, and keys out of logs.
        print(f"Run stopped ({type(error).__name__}). No automatic retry was performed.", file=sys.stderr)
        sys.exit(1)
