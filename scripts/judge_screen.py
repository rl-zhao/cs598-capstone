#!/usr/bin/env python3
"""Screen candidate judges for the clinical-support review (docs/clinical_review_plan.md, Section 5).

On the validation pilot sample (val_pilot/first50; never final results), each candidate judges MIMIC's principal and
CC/MCC codes mixed with planted codes (not documented, or a severity upgrade), blinded and shuffled. Default: a dry
run that checks the sample and prints the plan and cost estimate, without requests. --run sends requests (paid;
needs --max-coins); --report rescores saved answers (no requests). Row-level ledgers stay in
../data/derived/llm_eval/review/; aggregates go to results/judge_screen/.

Two designs (review plan, Section 5): v1 (first 50; unrelated-chapter plants, too easy, kept for the record) and
v2 (first 100; upgrades, plausible comorbidities, near misses and wrong principals). v1 picks two judges; v2 checks
each of the three judges against a minimum.

    python scripts/judge_screen.py --design v2                      # dry run, no requests
    python scripts/judge_screen.py --design v2 --run --max-coins 1.5
    python scripts/judge_screen.py --design v2 --report             # no requests
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc  # noqa: E402
from evaluation.clinical_review import (  # noqa: E402
    MIMIC, RUBRIC, RUBRIC_VERSION, code_list_text, judge_answer, parse_verdicts, rubric_sha256, screen_entries,
    screen_entries_v2, screen_scores,
)
from evaluation.code_validation import load_order_file  # noqa: E402
from evaluation.drg_pilot import (  # noqa: E402
    CoinBudget, LumenAccountStop, bind_retry, bind_run, bind_server_retry, bind_transport_retry, generate,
    load_samples, merge_resends, merge_retries, pending_retries, pending_server_retries, pending_transport_retries,
    read_events, read_retries, require_private_directory, retry_cut_off, retry_server_errors,
    retry_transport_failures, run_lock,
)
from evaluation.preflight import print_report, sample_checks  # noqa: E402
from llm.inference_options import request_kwargs, resolve_inference_settings, retry_settings  # noqa: E402

SAMPLE_DIR = DERIVED_ROOT / "llm_eval" / "val_pilot"
REVIEW_DIR = DERIVED_ROOT / "llm_eval" / "review"
OUTPUTS = {"v1": REPO_ROOT / "results" / "judge_screen", "v2": REPO_ROOT / "results" / "judge_screen_v2"}
MAX_ATTEMPTS, SERVER_RETRIES, TRANSPORT_RETRIES = 3, 2, 1  # the final runs' retry rules


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--candidates", nargs="+", help="Candidate keys from configs/judge_candidates.json (default: all).")
    parser.add_argument("--design", choices=("v1", "v2"), required=True)
    parser.add_argument("--limit", type=int, help="Admissions (default: the design's sample size).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="Send judge requests (paid). Needs --max-coins.")
    mode.add_argument("--report", action="store_true", help="Score saved answers; make no requests.")
    parser.add_argument("--max-coins", type=float, help="Stop before a request that could pass this many coins in total.")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    if args.run and not (args.max_coins and args.max_coins > 0):
        parser.error("--run needs a positive --max-coins (at most your Lumen balance)")
    return args


def load_config() -> dict:
    return json.loads((REPO_ROOT / "configs" / "judge_candidates.json").read_text(encoding="utf-8"))


def candidate_settings(candidate: dict) -> dict:
    return resolve_inference_settings(candidate["model"], **candidate["settings"])


def run_dir(design: str, key: str, limit: int) -> Path:
    prefix = "screen" if design == "v1" else "screen_v2"
    return REVIEW_DIR / f"{prefix}_{key}_val_first{limit}"


def build_samples(limit: int, design: str = "v1") -> tuple[list[dict], dict, dict]:
    """The screen sample with each admission's blinded code list attached as the judge's reference text."""
    samples = load_samples(SAMPLE_DIR / "llm_inputs.jsonl", SAMPLE_DIR / "llm_references.jsonl", limit)
    reference = REPO_ROOT / "reference"
    cc_mcc, _ = load_cc_mcc(reference / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
                            reference / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt")
    descriptions = load_order_file(reference / "icd10cm_order_2026.txt")
    lists = (screen_entries if design == "v1" else screen_entries_v2)(samples, cc_mcc, descriptions)
    for sample in samples:
        sample["code_reference"] = code_list_text(lists[sample["input_record"]["sample_id"]], descriptions)
    return samples, lists, cc_mcc


def ledger_usage(run_dir: Path) -> dict:
    """Token totals over every answered request in the ledger (originals and all retries)."""
    totals = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0}
    path = run_dir / "generation_events.jsonl"
    if not path.exists():
        return totals
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # an unfinished last line
        result = event.get("result")
        if isinstance(result, dict):
            totals["requests"] += 1
            for key in ("prompt_tokens", "completion_tokens"):
                totals[key] += (result.get("usage") or {}).get(key) or 0
    return totals


def send(samples: list[dict], run_dir: Path, model: str, settings: dict, max_tokens: int, budget: CoinBudget,
         timeout: float) -> None:
    """Originals, then lost-request re-sends, server-error retries and cut-off retries, as in the final runs."""
    from llm.lumen_client import code_encounter, get_client

    client = get_client().with_options(max_retries=0, timeout=timeout)
    call = budget.guard(lambda record: code_encounter(
        record, max_retries=1, model=model, client=client, system_prompt=RUBRIC,
        **request_kwargs(settings, max_tokens)), RUBRIC, max_tokens)
    try:
        generate(samples, run_dir, call, len(samples))
        attempts, originals = read_events(run_dir, len(samples))
        if pending_transport_retries(samples, attempts, originals, run_dir, TRANSPORT_RETRIES):
            retry_transport_failures(samples, run_dir, attempts, originals, call, TRANSPORT_RETRIES)
        _, resends = merge_resends(run_dir, attempts, originals)
        if pending_server_retries(samples, resends["after_transport"], run_dir, SERVER_RETRIES):
            retry_server_errors(samples, run_dir, resends["after_transport"], call, SERVER_RETRIES)
        merged, _ = merge_resends(run_dir, attempts, originals)
        if pending_retries(samples, merged, run_dir, MAX_ATTEMPTS):
            retry_cut_off(samples, run_dir, merged, call, MAX_ATTEMPTS)
    finally:
        client.close()


def score(samples: list[dict], lists: dict, run_dir: Path, price: list[float], config: dict) -> dict | None:
    if not (run_dir / "manifest.json").exists():
        return None
    attempts, originals = read_events(run_dir, len(samples))
    merged, resends = merge_resends(run_dir, attempts, originals)
    _, retries = read_retries(run_dir)
    final, cut_off_stats = merge_retries(merged, retries)
    verdicts, states = {}, {"not_sent": 0, "failed": 0, "cut_off": 0, "unparsed": 0, "parsed": 0, "complete": 0}
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        outcome = final.get(sample_id)
        result = outcome.get("result") if outcome else None
        if outcome is None:
            states["not_sent"] += 1
        elif result is None:
            states["failed"] += 1
        elif result.get("finish_reason") != "stop":
            states["cut_off"] += 1
        answer = judge_answer(result)
        if result is not None and result.get("finish_reason") == "stop" and answer is None:
            states["unparsed"] += 1
        if answer is not None:
            parsed = parse_verdicts(answer, lists[sample_id])
            verdicts[sample_id] = parsed
            states["parsed"] += 1
            states["complete"] += all(v is not None for v in parsed)
    usage = ledger_usage(run_dir)
    coins = (usage["prompt_tokens"] * price[0] + usage["completion_tokens"] * price[1]) / 1_000_000
    per_request = coins / usage["requests"] if usage["requests"] else None
    return {
        "admissions": len(samples), "answers": states, "parse_rate": states["parsed"] / len(samples),
        "usage": usage, "coins": round(coins, 4),
        "coins_per_admission": round(coins / len(samples), 5),
        "projected_full_review_coins": round(coins / len(samples) * config["full_review_requests"], 2),
        "mean_completion_tokens": round(usage["completion_tokens"] / usage["requests"]) if usage["requests"] else None,
        "coins_per_request": round(per_request, 5) if per_request else None,
        "retries": {"lost": resends["transport_stats"], "server": resends["server_stats"], "cut_off": cut_off_stats},
        **screen_scores({k: v for k, v in lists.items()}, verdicts),
    }


def check_minimum(results: dict, rule: dict) -> dict:
    """Screen v2's pre-stated pass/fail rule for each of the three judges (plan, Section 5)."""
    verdicts = {}
    for key, result in results.items():
        if result is None:
            verdicts[key] = "not run"
        elif result["parse_rate"] < rule["min_parse_rate"]:
            verdicts[key] = f"FAIL: parse rate {result['parse_rate']:.2f} < {rule['min_parse_rate']}"
        elif result["balanced_accuracy"] is None or result["balanced_accuracy"] < rule["min_balanced_accuracy"]:
            verdicts[key] = f"FAIL: balanced accuracy {fmt(result['balanced_accuracy'])} < {rule['min_balanced_accuracy']}"
        else:
            verdicts[key] = "pass"
    return {"rule": rule, "verdicts": verdicts}


def select(results: dict, config: dict) -> dict:
    """The pre-stated selection rule of screen v1 (plan, Section 5)."""
    eligible, excluded = [], {}
    for key, result in results.items():
        if result is None:
            excluded[key] = "not run"
        elif result["parse_rate"] < config["min_parse_rate"]:
            excluded[key] = f"parse rate {result['parse_rate']:.2f} < {config['min_parse_rate']}"
        elif result["projected_full_review_coins"] > config["max_full_review_coins"]:
            excluded[key] = f"projected {result['projected_full_review_coins']} coins > {config['max_full_review_coins']}"
        elif result["balanced_accuracy"] is None:
            excluded[key] = "no scored verdicts"
        else:
            eligible.append(key)
    ranked = sorted(eligible, key=lambda k: (-results[k]["balanced_accuracy"], results[k]["projected_full_review_coins"]))
    chosen, families = [], set()
    for key in ranked:
        family = config["candidates"][key]["family"]
        family = set(family) if isinstance(family, list) else {family}  # a merged model belongs to every base family
        if not family & families and len(chosen) < 2:
            chosen.append(key)
            families |= family
    return {"ranked": ranked, "chosen": chosen, "excluded": excluded}


def fmt(value, digits=2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def write_report(design: str, results: dict, selection: dict, truth_counts: dict, config: dict) -> None:
    output = OUTPUTS[design]
    output.mkdir(parents=True, exist_ok=True)
    summary = {"description": f"Judge screen {design} on val_pilot (aggregates only). Planted codes are presumed "
                              "unsupported, MIMIC's presumed supported; neither presumption is exact.",
               "design": design, "rubric_version": RUBRIC_VERSION, "rubric_sha256": rubric_sha256(),
               "entries": truth_counts, "candidates": results, "selection": selection}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    planted = sorted(k for k in truth_counts if not k.startswith(MIMIC))
    lines = [
        f"# Judge screen {design}", "",
        "Generated by `scripts/judge_screen.py`; do not edit by hand. Aggregate counts only.", "",
        f"Validation pilot sample, {sum(truth_counts.values())} judged code entries: " + ", ".join(
            f"{k} {v}" for k, v in sorted(truth_counts.items())) + ". Planted codes are presumed unsupported and "
        "MIMIC's presumed supported; neither is exact (a planted code may be documented, MIMIC may under- or "
        "upcode), so the numbers compare judges rather than measure accuracy. A planted code counts as caught unless "
        "labeled `supported`; a planted principal also when judged not appropriate as principal.", "",
        "| Candidate | Parsed / complete | " + " | ".join(f"Caught: {k.removeprefix('planted_')}" for k in planted)
        + " | MIMIC supported (principal / CC-MCC) | Balanced acc. | MIMIC principal appropriate | Coins (projected 500) |",
        "|---|---|" + "---|" * len(planted) + "---|---:|---|---|",
    ]
    for key, r in results.items():
        if r is None:
            lines.append(f"| {key} | not run |" + " |" * (len(planted) + 4))
            continue
        appropriate = r["mimic_principal_appropriate"]
        judged = sum(v for k, v in appropriate.items() if k != "missing")
        lines.append(
            f"| {key} ({config['candidates'][key]['model']}) | {r['answers']['parsed']} / {r['answers']['complete']} of "
            f"{r['admissions']} | " + " | ".join(fmt(r["caught_by_kind"].get(k)) for k in planted)
            + f" | {fmt(r['mimic_supported'])} ({fmt(r['mimic_principal_supported'])} / "
            f"{fmt(r['mimic_secondary_supported'])}) | {fmt(r['balanced_accuracy'])} | {appropriate.get('yes', 0)}/"
            f"{judged} yes | {r['coins']:.3f} ({r['projected_full_review_coins']}) |")
    if design == "v1":
        lines += ["", f"Selection (parse rate at least {config['min_parse_rate']}, projected full review at most "
                  f"{config['max_full_review_coins']} coins, ranked by balanced accuracy, two families): "
                  f"**{', '.join(selection['chosen']) or 'none'}**."]
        if selection["excluded"]:
            lines += ["", "Excluded: " + "; ".join(f"{k}: {v}" for k, v in selection["excluded"].items()) + "."]
    else:
        rule = selection["rule"]
        lines += ["", f"Minimum for each judge (stated before results): parse rate at least {rule['min_parse_rate']}, "
                  f"balanced accuracy at least {rule['min_balanced_accuracy']} (chance 0.5). "
                  + "; ".join(f"{k}: {v}" for k, v in selection["verdicts"].items()) + "."]
    lines += ["", "Labels per entry kind, principal judgments, answer states, retries and token usage are in "
              "`summary.json`.", ""]
    (output / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> int:
    args = parse_args()
    config = load_config()
    design = config["designs"][args.design]
    limit = args.limit or design["sample"]
    keys = args.candidates or design["candidates"]
    unknown = [k for k in keys if k not in config["candidates"]]
    if unknown:
        raise SystemExit(f"Unknown candidates: {unknown}")
    prices = json.loads((REPO_ROOT / "configs" / "model_prices.json").read_text(encoding="utf-8"))["models"]
    samples, lists, _ = build_samples(limit, args.design)
    checks = sample_checks(REPO_ROOT, samples, SAMPLE_DIR / "llm_inputs.jsonl", SAMPLE_DIR / "llm_references.jsonl")
    if not print_report(checks):
        return 2
    truth_counts = {}
    for entries in lists.values():
        for entry in entries:
            kind = entry.truth if entry.truth != MIMIC else f"{MIMIC}_{entry.role.split()[0]}"
            truth_counts[kind] = truth_counts.get(kind, 0) + 1
    print(f"Screen sample: {len(samples)} admissions, code entries {truth_counts}.")
    max_tokens = config["max_tokens"]

    if not args.run and not args.report:
        prompt_tokens = sum(len(RUBRIC) + len(json.dumps(s["input_record"]["input"])) + len(s["code_reference"])
                            for s in samples) / 3.4 / len(samples)
        print(f"Dry run, no requests. Rubric {RUBRIC_VERSION} (sha256 {rubric_sha256()[:12]}), about "
              f"{prompt_tokens:,.0f} prompt tokens per request.")
        total = 0.0
        for key in keys:
            candidate = config["candidates"][key]
            price = prices[candidate["model"]]
            expected = (prompt_tokens * price[0] + candidate["expected_completion_tokens"] * price[1]) / 1e6
            worst = (prompt_tokens * price[0] + max_tokens * price[1]) / 1e6
            total += expected * len(samples)
            print(f"  {key:9s} {candidate['model']:28s} about {expected * len(samples):.2f} coins "
                  f"(worst case {worst * len(samples):.2f}); full review about {expected * 500:.2f}; "
                  f"settings {json.dumps(candidate_settings(candidate))}")
        print(f"Estimated total: about {total:.2f} coins, plus retries. Send with --run --max-coins <coins>.")
        return 0

    budget = CoinBudget(args.max_coins, 0, 0) if args.run else None
    for key in keys:
        candidate = config["candidates"][key]
        settings = candidate_settings(candidate)
        directory = require_private_directory(run_dir(args.design, key, limit), DERIVED_ROOT)
        if args.run:
            directory.mkdir(parents=True, exist_ok=True)
            budget.input_price, budget.output_price = prices[candidate["model"]]
            with run_lock(directory):
                bind_run(directory, samples, candidate["model"], RUBRIC, condition=RUBRIC_VERSION, budget=len(samples),
                         comparison=f"judge screen {args.design}: MIMIC codes plus planted codes, val_pilot",
                         settings={**settings, "max_tokens": max_tokens})
                bind_retry(directory, {"max_attempts": MAX_ATTEMPTS, **retry_settings(settings, max_tokens)})
                bind_server_retry(directory, SERVER_RETRIES, {**settings, "max_tokens": max_tokens})
                bind_transport_retry(directory, TRANSPORT_RETRIES, {**settings, "max_tokens": max_tokens})
                print(f"{key}: sending (at most {args.max_coins - budget.spent:.2f} coins left this session).", flush=True)
                try:
                    send(samples, directory, candidate["model"], settings, max_tokens, budget, args.timeout)
                except LumenAccountStop as stop:
                    print(f"{key}: stopped: {stop}", flush=True)
                    break
    results = {key: score(samples, lists, run_dir(args.design, key, limit),
                          prices[config["candidates"][key]["model"]], config) for key in keys}
    selection = select(results, config) if args.design == "v1" else check_minimum(results, design["rule"])
    write_report(args.design, results, selection, truth_counts, config)
    for key, r in results.items():
        if r:
            print(f"{key}: parsed {r['answers']['parsed']}/{r['admissions']}, balanced accuracy "
                  f"{fmt(r['balanced_accuracy'])}, {r['coins']:.3f} coins")
    outcome = selection["chosen"] if args.design == "v1" else selection["verdicts"]
    print(f"Result: {outcome}. Report: {OUTPUTS[args.design] / 'README.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
