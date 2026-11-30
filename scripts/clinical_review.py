#!/usr/bin/env python3
"""Final clinical-support review (docs/clinical_review_plan.md, Sections 3, 4 and 6).

For each of the first 500 test admissions, every judge gets one blinded request: the clinical record and the pooled
list of every principal diagnosis and CC/MCC secondary reported by MIMIC or by any core final run (all core models
and prompts, with and without the principal retry), shuffled (seed 598), with no source, CC/MCC status, DRG, weight
or quotes. An admission with more than 40 entries is split into requests of at most 40. Gemma's optional coding
runs are not pooled: Gemma is a judge.

    python scripts/clinical_review.py                                   # dry run: pool sizes and cost, no requests
    python scripts/clinical_review.py --run --max-coins 9.5             # all three judges, cheapest first
    python scripts/clinical_review.py --run --max-coins 2 --judges gemma4 nemotron
    python scripts/clinical_review.py --status                          # progress table only, no requests
    python scripts/clinical_review.py --report                          # answer states and coins, no requests
    python scripts/clinical_review.py --retry-unparsed --max-coins 1    # re-ask unreadable answers once (Amendment 1)

--run shows the final runs' progress table (scripts/final_runs.py), one row per judge, redrawn while each judge's
requests go out in a child process logged to its ledger folder (review.log).

--run first checks every core run with the final-runs postflight and refuses unless all are complete and match the
plan, so the pooled lists are final before the first request (their hash is pinned in each judge's manifest). Rerun
the same command to continue: requests already answered are never repeated. Judges are separate runs, so they can be
run on different accounts if every core run folder is on that machine too.

Row-level files (ledgers, verdicts, the pooled entry list with sources) stay in ../data/derived/llm_eval/review/;
aggregates go to results/clinical_review/. The analysis (plan, Section 7) is a separate step.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
sys.path.insert(0, str(REPO_ROOT / "src"))

import final_runs  # noqa: E402
import judge_screen  # noqa: E402
from data.icd10_analysis import load_cc_mcc  # noqa: E402
from evaluation.clinical_review import (  # noqa: E402
    MAX_CODES_PER_REQUEST, PRINCIPAL, RUBRIC, RUBRIC_VERSION, Entry, code_list_text, judge_answer, parse_verdicts,
    pooled_entries, request_chunks, rubric_sha256,
)
from evaluation.code_validation import CodeValidator, load_order_file  # noqa: E402
from evaluation.drg_pilot import (  # noqa: E402
    CoinBudget, LumenAccountStop, bind_retry, bind_run, bind_server_retry, bind_transport_retry, load_samples,
    merge_resends, merge_retries, read_events, read_retries, require_private_directory, run_lock,
)
from evaluation.preflight import print_report, sample_checks  # noqa: E402
from llm.inference_options import retry_settings  # noqa: E402

LLM_EVAL = DERIVED_ROOT / "llm_eval"
RUNS = LLM_EVAL / "runs"
REVIEW_DIR = LLM_EVAL / "review"
OUTPUT = REPO_ROOT / "results" / "clinical_review"
SCREEN_SUMMARY = REPO_ROOT / "results" / "judge_screen_v2" / "summary.json"
CLAIMS_FILE = "generated_claims_fixed_procedures.tsv"  # the primary measure's scored codes (unrecognized removed)
MAX_ATTEMPTS, SERVER_RETRIES, TRANSPORT_RETRIES = judge_screen.MAX_ATTEMPTS, judge_screen.SERVER_RETRIES, \
    judge_screen.TRANSPORT_RETRIES
UNPARSED_RETRY_SUFFIX = "__unparsed_retry"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--judges", nargs="+", help="Judge keys from configs/judge_candidates.json (default: review.judges).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="Send judge requests (paid). Needs --max-coins.")
    mode.add_argument("--report", action="store_true", help="Summarize saved answers; make no requests.")
    mode.add_argument("--status", action="store_true", help="Show the progress table only; make no requests.")
    mode.add_argument("--send", metavar="JUDGE", help=argparse.SUPPRESS)  # one judge's requests; started by --run
    mode.add_argument("--retry-unparsed", action="store_true",
                      help="Re-ask once every completed but unparsed answer (paid; plan Amendment 1). Needs --max-coins.")
    parser.add_argument("--max-coins", type=float, help="Stop before a request that could pass this many coins in total.")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    if (args.run or args.send or args.retry_unparsed) and not (args.max_coins and args.max_coins > 0):
        parser.error("--run needs a positive --max-coins (at most your Lumen balance)")
    return args


def core_runs(plan: dict) -> list[tuple[str, str, str]]:
    """(model key, condition, run name) of every core final run, in plan order. Optional runs are never pooled."""
    return [(key, condition, final_runs.run_name(key, condition, plan["limit"]))
            for person in plan["people"] for key, condition in plan["people"][person]]


def read_claims(path: Path) -> dict[str, tuple[str, list[str]]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["hadm_id"]: (row.get("principal_dx") or "", [c for c in (row.get("secondary_dxes") or "").split(";") if c])
                for row in csv.DictReader(handle, delimiter="\t")}


def postflight(plan: dict, samples: list[dict]) -> list[str]:
    """Problems that block the review: any core run not complete or not matching the plan."""
    validator = CodeValidator(load_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt"), {})
    problems = []
    for key, condition, name in core_runs(plan):
        report = final_runs.verify_run(plan, key, condition, samples, validator)
        problems += [f"{name}: {line}" for line in report["mismatches"] + report["incomplete"]]
    return problems


def build_requests(plan: dict) -> tuple[list[dict], list[dict], dict]:
    """The judge requests (one sample per request) and the private entry list that maps verdicts back to sources."""
    limit = plan["limit"]
    samples = load_samples(LLM_EVAL / "llm_inputs.jsonl", LLM_EVAL / "llm_references.jsonl", limit)
    reference = REPO_ROOT / "reference"
    cc_mcc, _ = load_cc_mcc(reference / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
                            reference / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt")
    descriptions = load_order_file(reference / "icd10cm_order_2026.txt")
    sources: dict[str, dict] = {}
    present = {}
    for _, _, name in core_runs(plan):
        for folder in (name, f"{name}__pdx_feedback"):
            claims = read_claims(RUNS / folder / CLAIMS_FILE)
            present[folder] = bool(claims)
            if claims:
                sources[folder] = claims
    requests, entry_rows = [], []
    stats = Counter()
    for sample in samples:
        record = sample["input_record"]
        hadm = str(record["hadm_id"])
        claims = {name: by_hadm[hadm] for name, by_hadm in sources.items() if hadm in by_hadm}
        judged, unjudgeable = pooled_entries(sample["reference"], claims, cc_mcc, descriptions)
        stats["unjudgeable_entries"] += len(unjudgeable)
        chunks = request_chunks(judged, record["sample_id"])
        stats["admissions_split"] += len(chunks) > 1
        stats["admissions_without_codes"] += not chunks
        for part, chunk in enumerate(chunks, 1):
            request_id = record["sample_id"] if len(chunks) == 1 else f"{record['sample_id']}#{part}"
            requests.append({"input_record": {**record, "sample_id": request_id},
                             "code_reference": code_list_text(chunk, descriptions)})
            entry_rows.append({"request_id": request_id, "sample_id": record["sample_id"], "hadm_id": hadm,
                               "entries": [{"code": e.code, "role": e.role, "sources": judged[e]} for e in chunk]})
        if unjudgeable:
            entry_rows.append({"request_id": None, "sample_id": record["sample_id"], "hadm_id": hadm,
                               "unjudgeable": [{"code": e.code, "role": e.role, "sources": s}
                                               for e, s in unjudgeable.items()]})
    sizes = [len(row["entries"]) for row in entry_rows if row["request_id"]]
    roles = Counter(e["role"] for row in entry_rows if row["request_id"] for e in row["entries"])
    pool = {"admissions": len(samples), "requests": len(requests), "entries": sum(sizes),
            "entries_by_role": dict(roles), "entries_per_request_mean": round(sum(sizes) / len(sizes), 1) if sizes else 0,
            "entries_per_request_max": max(sizes, default=0), "max_per_request": MAX_CODES_PER_REQUEST,
            **dict(stats), "source_folders": present}
    return requests, entry_rows, pool


def write_entries(entry_rows: list[dict]) -> None:
    """Write the private entry list once; a later run must rebuild exactly the same one."""
    path = require_private_directory(REVIEW_DIR, DERIVED_ROOT) / "final_review_entries.jsonl"
    text = "".join(json.dumps(row, sort_keys=True) + "\n" for row in entry_rows)
    if path.exists():
        if path.read_text(encoding="utf-8") != text:
            raise SystemExit(f"{path.name} differs from the lists rebuilt now (a source run changed?). Not sending.")
        return
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def run_dir(key: str, limit: int) -> Path:
    return REVIEW_DIR / f"final_{key}_first{limit}"


def final_outcomes(directory: Path, count: int) -> tuple[dict, dict, dict]:
    """Each request's scored outcome after lost-request, server-error and cut-off retries (as the coding runs)."""
    attempts, originals = read_events(directory, count)
    merged, resends = merge_resends(directory, attempts, originals)
    _, retries = read_retries(directory)
    final, cut_off_stats = merge_retries(merged, retries)
    return final, resends, cut_off_stats


def answer_state(outcome: dict | None) -> tuple[str, dict | None]:
    result = outcome.get("result") if outcome else None
    answer = judge_answer(result)
    return ("not_sent" if outcome is None else "failed" if result is None else "cut_off"
            if result.get("finish_reason") != "stop" else "unparsed" if answer is None else "parsed"), answer


def unparsed_retry_dir(directory: Path) -> Path:
    """The separate run that re-asked a judge's completed but unreadable answers once (plan Amendment 1)."""
    return directory.with_name(directory.name + UNPARSED_RETRY_SUFFIX)


def unparsed_requests(requests: list[dict], directory: Path) -> list[dict]:
    """Requests whose scored answer finished normally but could not be parsed (not failed, cut off or unsent)."""
    final, _, _ = final_outcomes(directory, len(requests))
    return [r for r in requests if answer_state(final.get(r["input_record"]["sample_id"]))[0] == "unparsed"]


def retry_answers(directory: Path) -> dict[str, dict | None]:
    """Parsed answers of the unparsed-answer re-ask, by request id (empty when it was never run)."""
    retry = unparsed_retry_dir(directory)
    if not (retry / "manifest.json").exists():
        return {}
    count = json.loads((retry / "manifest.json").read_text(encoding="utf-8"))["request_budget"]
    final, _, _ = final_outcomes(retry, count)
    return {request_id: answer_state(outcome)[1] for request_id, outcome in final.items()}


def judge_verdicts(entry_rows: list[dict], directory: Path, use_retry: bool = True) -> dict[str, list[dict | None]]:
    """One judge's verdicts per request id, in entry order; None for every entry of a request without an answer.

    With ``use_retry``, a request whose answer was unreadable takes the re-ask's answer when that one parsed.
    """
    rows = [row for row in entry_rows if row["request_id"]]
    final, _, _ = final_outcomes(directory, len(rows))
    retried = retry_answers(directory) if use_retry else {}
    verdicts = {}
    for row in rows:
        entries = [Entry(e["code"], e["role"]) for e in row["entries"]]
        state, answer = answer_state(final.get(row["request_id"]))
        if state == "unparsed":
            answer = retried.get(row["request_id"])
        verdicts[row["request_id"]] = parse_verdicts(answer, entries) if answer else [None] * len(entries)
    return verdicts


def score(requests: list[dict], entry_rows: list[dict], directory: Path, price: list[float]) -> dict | None:
    if not (directory / "manifest.json").exists():
        return None
    final, resends, cut_off_stats = final_outcomes(directory, len(requests))
    entries = {row["request_id"]: [Entry(e["code"], e["role"]) for e in row["entries"]]
               for row in entry_rows if row["request_id"]}
    states = Counter()
    labels = {PRINCIPAL: Counter(), "secondary": Counter()}
    appropriate = Counter()
    retried = retry_answers(directory)
    for request in requests:
        request_id = request["input_record"]["sample_id"]
        state, answer = answer_state(final.get(request_id))
        if state == "unparsed" and retried.get(request_id):
            state, answer = "parsed_on_retry", retried[request_id]
        states["unparsed_retried"] += state == "parsed_on_retry" or (state == "unparsed" and request_id in retried)
        states[state] += 1
        verdicts = parse_verdicts(answer, entries[request_id]) if answer else [None] * len(entries[request_id])
        for entry, verdict in zip(entries[request_id], verdicts):
            labels[entry.role][verdict["label"] if verdict else "missing"] += 1
            if entry.role == PRINCIPAL:
                appropriate[(verdict or {}).get("principal_appropriate") or "missing"] += 1
    usage = judge_screen.ledger_usage(directory)
    if retried:
        extra = judge_screen.ledger_usage(unparsed_retry_dir(directory))
        usage = {k: usage.get(k, 0) + extra.get(k, 0) for k in usage.keys() | extra.keys()}
    coins = (usage["prompt_tokens"] * price[0] + usage["completion_tokens"] * price[1]) / 1_000_000
    return {"requests": len(requests), "answers": dict(states),
            "parse_rate": (states["parsed"] + states["parsed_on_retry"]) / len(requests),
            "labels": {role: dict(c) for role, c in labels.items()}, "principal_appropriate": dict(appropriate),
            "usage": usage, "coins": round(coins, 4),
            "retries": {"lost": resends["transport_stats"], "server": resends["server_stats"], "cut_off": cut_off_stats}}


def estimate(requests: list[dict], config: dict, keys: list[str], prices: dict, quiet: bool = False) -> dict:
    """Cost from screen v2's measured tokens: completion per request as measured (low) and scaled by list length."""
    screen = json.loads(SCREEN_SUMMARY.read_text(encoding="utf-8"))
    screen_entries = sum(screen["entries"].values()) / screen["candidates"][keys[0]]["admissions"]
    prompt = sum(len(RUBRIC) + len(json.dumps(r["input_record"]["input"])) + len(r["code_reference"])
                 for r in requests) / 3.4
    entries = sum(r["code_reference"].count("\n") for r in requests)
    total_low = total_scaled = 0.0
    estimates = {}
    for key in keys:
        model = config["candidates"][key]["model"]
        price = prices[model]
        completion = screen["candidates"][key]["mean_completion_tokens"]
        low = (prompt * price[0] + completion * len(requests) * price[1]) / 1e6
        scaled = (prompt * price[0] + completion * entries / screen_entries * price[1]) / 1e6
        worst = (prompt * price[0] + config["max_tokens"] * len(requests) * price[1]) / 1e6
        total_low, total_scaled = total_low + low, total_scaled + scaled
        estimates[key] = (low, scaled)
        if not quiet:
            print(f"  {key:9s} {model:28s} about {low:.2f} to {scaled:.2f} coins (worst case {worst:.2f})")
    if quiet:
        return estimates
    print(f"Estimated total: about {total_low:.2f} to {total_scaled:.2f} coins plus retries (the low end assumes "
          f"answers as long as screen v2's, which had {screen_entries:.1f} codes per request; the high end scales "
          "them with list length).")
    return estimates


def write_report(pool: dict, results: dict, config: dict) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    summary = {"description": "Final clinical-support review: request status and label counts (aggregates only). "
                              "The analysis (plan, Section 7) is separate.",
               "rubric_version": RUBRIC_VERSION, "rubric_sha256": rubric_sha256(), "pool": pool, "judges": results}
    (OUTPUT / "judging.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    roles = pool["entries_by_role"]
    lines = ["# Clinical review: judging status", "",
             "Generated by `scripts/clinical_review.py`; do not edit by hand. Aggregate counts only.", "",
             f"{pool['admissions']} admissions, {pool['requests']} requests per judge, {pool['entries']} judged entries "
             f"({roles.get(PRINCIPAL, 0)} principal candidates, {roles.get('secondary', 0)} CC/MCC secondaries; "
             f"{pool['entries_per_request_mean']} per request, at most {pool['entries_per_request_max']}). "
             f"{pool.get('admissions_split', 0)} admissions split into several requests; "
             f"{pool.get('unjudgeable_entries', 0)} entries without a FY 2026 description not judged. "
             f"Source folders pooled: {sum(pool['source_folders'].values())} of {len(pool['source_folders'])}.", "",
             "| Judge | Parsed | Failed / cut off / unparsed / not sent | Unsupported labels (principal; secondary) "
             "| Missing verdicts | Coins |", "|---|---|---|---|---|---:|"]
    for key, r in results.items():
        if r is None:
            lines.append(f"| {key} | not started | | | | |")
            continue
        a = r["answers"]
        unsupported = lambda role: sum(r["labels"][role].get(k, 0) for k in
                                       ("specificity_unsupported", "not_documented", "contradicted"))
        missing = sum(r["labels"][role].get("missing", 0) for role in r["labels"])
        on_retry = (f" (+{a.get('parsed_on_retry', 0)} of {a['unparsed_retried']} re-asked)"
                    if a.get("unparsed_retried") else "")
        lines.append(f"| {key} ({config['candidates'][key]['model']}) | {a.get('parsed', 0)}{on_retry} / {r['requests']} | "
                     f"{a.get('failed', 0)} / {a.get('cut_off', 0)} / {a.get('unparsed', 0)} / {a.get('not_sent', 0)} | "
                     f"{unsupported(PRINCIPAL)}; {unsupported('secondary')} | {missing} | {r['coins']:.3f} |")
    lines += ["", "Labels by role, principal judgments, retries and token usage are in `judging.json`.", ""]
    (OUTPUT / "judging.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def send_one(args, config: dict, plan: dict, requests: list[dict], entry_rows: list[dict], prices: dict) -> int:
    """One judge's requests (the child process --run starts). Exit 3 when paused by coins or the account."""
    key = args.send
    write_entries(entry_rows)  # refuses if the pooled lists changed since --run wrote them
    return send_requests(key, args, config, run_dir(key, plan["limit"]), requests, prices,
                         "final clinical-support review: pooled codes of every core run and MIMIC")


def retry_unparsed(args, config: dict, plan: dict, keys: list[str], requests: list[dict], entry_rows: list[dict],
                   prices: dict) -> int:
    """Plan Amendment 1: re-ask once each request whose answer finished normally but could not be parsed.

    Same rubric, request and settings, in a separate run folder with its own ledger; the judge's run is not edited.
    The set is fixed once the judge's run is complete, and pinned in the retry run's manifest.
    """
    write_entries(entry_rows)
    code = 0
    for key in keys:
        source = run_dir(key, plan["limit"])
        if not (source / "manifest.json").exists():
            print(f"{key}: not started; nothing to retry.")
            continue
        final, _, _ = final_outcomes(source, len(requests))
        states = Counter(answer_state(final.get(r["input_record"]["sample_id"]))[0] for r in requests)
        if states["not_sent"] or states["failed"] or states["cut_off"]:
            print(f"{key}: run not complete ({dict(states)}); finish it with --run first.")
            code = code or 3
            continue
        subset = unparsed_requests(requests, source)
        if not subset:
            print(f"{key}: no unparsed answers.")
            continue
        print(f"{key}: re-asking {len(subset)} unparsed answers once.", flush=True)
        result = send_requests(key, args, config, unparsed_retry_dir(source), subset, prices,
                               "one re-ask of completed but unparsed judge answers (clinical review plan Amendment 1)")
        code = code or result
    return code


def send_requests(key: str, args, config: dict, directory: Path, requests: list[dict], prices: dict,
                  comparison: str) -> int:
    candidate = config["candidates"][key]
    settings = judge_screen.candidate_settings(candidate)
    max_tokens = config["max_tokens"]
    directory = require_private_directory(directory, DERIVED_ROOT)
    directory.mkdir(parents=True, exist_ok=True)
    budget = CoinBudget(args.max_coins, *prices[candidate["model"]])
    with run_lock(directory):
        bind_run(directory, requests, candidate["model"], RUBRIC, condition=RUBRIC_VERSION, budget=len(requests),
                 comparison=comparison, settings={**settings, "max_tokens": max_tokens})
        bind_retry(directory, {"max_attempts": MAX_ATTEMPTS, **retry_settings(settings, max_tokens)})
        bind_server_retry(directory, SERVER_RETRIES, {**settings, "max_tokens": max_tokens})
        bind_transport_retry(directory, TRANSPORT_RETRIES, {**settings, "max_tokens": max_tokens})
        print(f"Run {key}: sending, at most {args.max_coins:.2f} coins.", flush=True)
        try:
            judge_screen.send(requests, directory, candidate["model"], settings, max_tokens, budget, args.timeout)
        except LumenAccountStop as stop:
            print(f"Run paused: {stop}", flush=True)
            return 3
    print(f"Run {key}: done, about {budget.spent:.2f} coins this session.", flush=True)
    return 0


def show_progress(args, config: dict, plan: dict, keys: list[str], requests: list[dict], prices: dict) -> int:
    """The final runs' table, one row per judge; with --run, each judge's child process runs while it redraws."""
    limit, total = plan["limit"], len(requests)
    price = {key: tuple(prices[config["candidates"][key]["model"]]) for key in keys}
    per_request = {key: high / total for key, (_, high) in estimate(requests, config, keys, prices, quiet=True).items()}

    def rows() -> list[dict]:
        return [final_runs.progress(run_dir(key, limit).name, total, price[key], REVIEW_DIR) for key in keys]

    if os.name == "nt":
        os.system("")  # enables ANSI redraws in Windows terminals
    display = final_runs.Display()

    def table(status: str):
        return display.render(f"({total} requests per judge)", rows(), status, total, [per_request[k] for k in keys],
                              heading="Clinical review")

    if args.status:
        display.show(table("Status only; no requests."))
        return 0
    final_runs.keep_awake()
    spent_before = sum(row["coins"] for row in rows())
    with display.updating():
        for key in keys:
            directory = run_dir(key, limit)
            if final_runs.progress(directory.name, total, price[key], REVIEW_DIR)["state"] == "done":
                continue
            budget = args.max_coins - (sum(row["coins"] for row in rows()) - spent_before)
            if budget <= 0.05:
                display.show(table("Balance used up. Rerun the same command later with your new balance."))
                return 3
            directory.mkdir(parents=True, exist_ok=True)
            log = directory / "review.log"
            message = f"{key}: sending (up to {budget:.2f} coins left this session). Log: {log}"
            command = [sys.executable, "scripts/clinical_review.py", "--send", key, "--max-coins", f"{budget:.2f}",
                       "--timeout", str(args.timeout)]
            code = final_runs.run_step(command, log, lambda: display.show(table(message)))
            if code == 3:
                display.show(table(f"Paused: {final_runs.last_line(log)}\nRerun the same command later."))
                return 3
            if code != 0:
                display.show(table(f"Stopped ({key}, exit {code}): {final_runs.last_line(log)}\n"
                                   "Nothing is lost. Check the log, fix the cause, then rerun."))
                return code
            partial = directory / (final_runs.STATE_FILE + ".tmp")
            partial.write_text(json.dumps({"done": True, "finished": time.strftime("%Y-%m-%d %H:%M")}) + "\n",
                               encoding="utf-8")
            os.replace(partial, directory / final_runs.STATE_FILE)
        display.show(table("All judges are done. Report: results/clinical_review/judging.md"))
    return 0


def main() -> int:
    args = parse_args()
    config = judge_screen.load_config()
    plan = json.loads(final_runs.PLAN.read_text(encoding="utf-8"))
    keys = args.judges or config["review"]["judges"]
    unknown = [k for k in keys if k not in config["review"]["judges"]]
    if unknown:
        raise SystemExit(f"Not a frozen judge: {unknown} (review.judges in configs/judge_candidates.json)")
    prices = json.loads((REPO_ROOT / "configs" / "model_prices.json").read_text(encoding="utf-8"))["models"]
    requests, entry_rows, pool = build_requests(plan)
    samples = load_samples(LLM_EVAL / "llm_inputs.jsonl", LLM_EVAL / "llm_references.jsonl", plan["limit"])
    if not print_report(sample_checks(REPO_ROOT, samples, LLM_EVAL / "llm_inputs.jsonl", LLM_EVAL / "llm_references.jsonl")):
        return 2
    missing = [folder for folder, ok in pool["source_folders"].items() if not ok and "__pdx_feedback" not in folder]
    print(f"Pool: {pool['admissions']} admissions, {pool['requests']} requests per judge, {pool['entries']} entries "
          f"{pool['entries_by_role']}, {pool['entries_per_request_mean']} per request (max "
          f"{pool['entries_per_request_max']}), {pool.get('admissions_split', 0)} admissions split, "
          f"{pool.get('unjudgeable_entries', 0)} unjudgeable entries.")
    if missing:
        print(f"Core runs not on this machine ({len(missing)}): {', '.join(missing)}. The pool will grow when they arrive.")

    if not (args.run or args.report or args.status or args.send or args.retry_unparsed):
        print(f"Dry run, no requests. Rubric {RUBRIC_VERSION} (sha256 {rubric_sha256()[:12]}).")
        estimate(requests, config, keys, prices)
        for key in keys:
            if (run_dir(key, plan["limit"]) / "manifest.json").exists():
                subset = unparsed_requests(requests, run_dir(key, plan["limit"]))
                if subset:
                    print(f"  {key}: {len(subset)} unparsed answers (--retry-unparsed re-asks them once)")
        return 0

    if args.send:
        return send_one(args, config, plan, requests, entry_rows, prices)
    code = 0
    if args.retry_unparsed:
        code = retry_unparsed(args, config, plan, keys, requests, entry_rows, prices)
    if args.run:
        problems = postflight(plan, samples)
        if problems:
            print("Not sending: the final-runs postflight found problems (python scripts/final_runs.py all --verify):")
            for line in problems:
                print(f"  - {line}")
            return 3
        write_entries(entry_rows)
    if args.run or args.status:
        code = show_progress(args, config, plan, keys, requests, prices)
        if args.status:
            return 0

    results = {key: score(requests, entry_rows, run_dir(key, plan["limit"]), prices[config["candidates"][key]["model"]])
               for key in config["review"]["judges"]}
    write_report(pool, results, config)
    for key, r in results.items():
        if r:
            print(f"{key}: parsed {r['answers'].get('parsed', 0)}/{r['requests']}, {r['coins']:.3f} coins")
    print(f"Report: {OUTPUT / 'judging.md'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
