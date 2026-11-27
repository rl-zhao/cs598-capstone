#!/usr/bin/env python3
"""Run your share of the final runs, with a live progress table. Rerun the same command until it says done.

    python scripts/final_runs.py raymond --balance 9.5     # run, spending at most 9.5 coins
    python scripts/final_runs.py raymond --check            # environment check before your first run; no requests
    python scripts/final_runs.py raymond --status           # progress table only; no requests
    python scripts/final_runs.py raymond --balance 9.5 --optional   # also your optional runs, after the core ones
    python scripts/final_runs.py all --verify               # postflight of every planned run on this machine

Reads your assigned runs from configs/final_runs.json: your core runs ('people'), then, only with --optional,
your optional runs ('optional'; extra models run if time and coins allow). For each run, in order, it starts run_pipeline.py with
the run's pinned settings, then scripts/rerun_invalid_principals.py, and redraws the table from the ledgers
every few seconds. Everything resumes from the ledgers, so stopping (Ctrl+C, a closed laptop, a crash) and
rerunning never repeats a finished request. The pipeline itself applies every retry rule in AGENTS.md:

- a response cut off at the output cap (including a reasoning loop): retried, up to 3 attempts in all;
- an original that timed out, lost its connection or was cut short by a crash: re-sent once (--transport-retries 1);
- HTTP 500/502/503/504: re-sent up to 2 times (--server-error-retries 2);
- an invalid principal diagnosis: re-asked once, with the real codes near it (principal retry);
- out of coins, rate limited or key rejected (HTTP 401/402/403/429): pauses without using up the admission.

Ctrl+C releases the request in flight, so the next run sends it again. Lumen may have charged a lost or
interrupted request, so its re-send can cost twice. Paid requests: set --balance to at most the balance
shown in Lumen. The table shows counts only, never identifiers or text. Makes no requests with --status.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DERIVED_ROOT = REPO_ROOT.parent / "data" / "derived"
RUNS = DERIVED_ROOT / "llm_eval" / "runs"
sys.path.insert(0, str(REPO_ROOT / "src"))

from evaluation.code_validation import CodeValidator, load_order_file  # noqa: E402
from evaluation.drg_pilot import (  # noqa: E402
    SERVER_RETRY_TRIGGER, TRANSPORT_RETRY_TRIGGER, has_invalid_principal, is_cut_off, load_samples, lock_owner,
    merge_resends, process_alive,
    merge_retries, pending_retries, pending_server_retries, pending_transport_retries, read_events, read_retries,
)
from evaluation.preflight import sha256_text  # noqa: E402
from evaluation.principal_feedback import read_feedback, template_sha256  # noqa: E402
from llm.inference_options import retry_settings  # noqa: E402
from llm.prompts import PROMPTS  # noqa: E402

PLAN = REPO_ROOT / "configs" / "final_runs.json"
PRICES = REPO_ROOT / "configs" / "model_prices.json"
STATE_FILE = "final_runs_state.json"
REDRAW_SECONDS = 3


def run_name(model_key: str, condition: str, limit: int) -> str:
    return f"final_{model_key}_{condition}_first{limit}"


def is_locked(plan: dict) -> bool:
    """Final-run requests are sent only once the plan's status no longer says PROVISIONAL."""
    return not plan.get("status", "").upper().startswith("PROVISIONAL")


def assignments(plan: dict, person: str, include_optional: bool = True) -> list[tuple[str, str, bool]]:
    """(model key, condition, optional) for one person: core runs first, then optional ones."""
    core = [(key, condition, False) for key, condition in plan["people"].get(person, [])]
    extra = [(key, condition, True) for key, condition in plan.get("optional", {}).get(person, [])]
    return core + (extra if include_optional else [])


def _tokens(event: dict) -> tuple[int, int]:
    usage = (event.get("result") or {}).get("usage") or {}
    return usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0


def progress(name: str, limit: int, price: tuple[float, float], runs_dir: Path = RUNS) -> dict:
    """Counts for one run from its ledgers. Reads row-level files locally and returns counts only.
    ``runs_dir`` lets the clinical review reuse it for its judge ledgers."""
    run_dir = runs_dir / name
    row = {"run": name, "originals": 0, "answered": 0, "failed": 0, "sending": 0, "interrupted": 0, "cut_off_now": 0,
           "cut_off_retries": 0, "server_retries": 0, "lost_retries": 0, "principal_retries": 0, "principal_fixed": 0,
           "coins": 0.0, "state": "not started"}
    if not (run_dir / "generation_events.jsonl").exists():
        return row
    attempts, originals = read_events(run_dir, limit)
    after_server, resends = merge_resends(run_dir, attempts, originals)
    server, transport = resends["server"], resends["transport"]
    _, retries = read_retries(run_dir)
    merged, _ = merge_retries(after_server, retries)
    events = [*originals.values(), *(e for h in [*server.values(), *transport.values(), *retries.values()] for e in h)]
    feedback_dir = runs_dir / f"{name}__pdx_feedback"
    feedback = read_feedback(feedback_dir)[1] if (feedback_dir / "feedback_events.jsonl").exists() else {}
    events += list(feedback.values())
    prompt_tokens = sum(_tokens(e)[0] for e in events)
    completion_tokens = sum(_tokens(e)[1] for e in events)
    state = json.loads((run_dir / STATE_FILE).read_text(encoding="utf-8")) if (run_dir / STATE_FILE).exists() else {}
    # An original without an answer is the request in flight while the run's process holds its lock.
    owner = lock_owner(run_dir)
    running = (run_dir / ".run.lock").exists() and (owner is None or process_alive(owner))
    waiting = sum(sample not in merged for sample in attempts)
    row.update(
        originals=len(attempts),
        answered=sum(o.get("result") is not None for o in merged.values()),
        failed=sum(o.get("result") is None for o in merged.values()),
        sending=min(waiting, 1) if running else 0,
        interrupted=waiting - (min(waiting, 1) if running else 0),  # no answer and not being sent: not yet re-sent
        cut_off_now=sum(is_cut_off(o) for o in merged.values()),
        cut_off_retries=sum(len(h) for h in retries.values()),
        server_retries=sum(len(h) for h in server.values()),
        lost_retries=sum(len(h) for h in transport.values()),
        principal_retries=len(feedback),
        coins=(prompt_tokens * price[0] + completion_tokens * price[1]) / 1_000_000,
        state="done" if state.get("done") else ("in progress" if attempts else "not started"),
    )
    return row


def render_table(person: str, rows: list[dict], status: str, limit: int, estimates: list[float],
           optional: list[bool] | None = None, heading: str = "Final runs for") -> str:
    headers = ("Run", "State", "Originals", "Answered", "Failed", "Sending", "Interrupted", "Cut off", "Cut-off retries",
               "5xx retries", "Lost-request retries", "Principal retries", "Coins", "Est. left")
    table = [headers]
    for index, (row, estimate) in enumerate(zip(rows, estimates)):
        label = row["run"] + (" (optional)" if optional and optional[index] else "")
        left = 0.0 if row["state"] == "done" else max(0.0, (limit - row["originals"]) * estimate)
        table.append((
            label, row["state"], f'{row["originals"]}/{limit}', str(row["answered"]), str(row["failed"]),
            str(row["sending"]), str(row["interrupted"]), str(row["cut_off_now"]), str(row["cut_off_retries"]),
            str(row["server_retries"]), str(row["lost_retries"]), str(row["principal_retries"]), f'{row["coins"]:.2f}', f"{left:.2f}",
        ))
    widths = [max(len(line[i]) for line in table) for i in range(len(headers))]
    lines = [f"{heading} {person}  ({time.strftime('%H:%M:%S')})", ""]
    for index, line in enumerate(table):
        lines.append("  ".join(cell.ljust(width) for cell, width in zip(line, widths)))
        if index == 0:
            lines.append("  ".join("-" * width for width in widths))
    total = sum(row["coins"] for row in rows)
    lines += ["", f"Coins spent on these runs so far: {total:.2f}"]
    if optional and any(optional):
        lines.append("Optional runs start only with --optional, after every core run is done.")
    lines += ["", status]
    return "\n".join(lines)


def short_name(run: str) -> tuple[str, str]:
    """('glm53', 'neutral') from 'final_glm53_neutral_first500'."""
    body = run.removeprefix("final_").rsplit("_first", 1)[0]
    for key in ("ds41_1017", "glm53", "beam", "gemma4", "nemotron"):
        if body.startswith(key + "_"):
            return key, body[len(key) + 1:]
    return body, ""


RETRY_KEYS = ("cut_off_retries", "server_retries", "lost_retries", "principal_retries")


def render_rich(person: str, rows: list[dict], status: str, limit: int, estimates: list[float],
                optional: list[bool] | None = None, heading: str = "Final runs for"):
    """The progress table with colors and progress bars (needs the `rich` package)."""
    from rich import box
    from rich.console import Group
    from rich.progress_bar import ProgressBar
    from rich.table import Table
    from rich.text import Text

    def count(value: int, style: str) -> Text:
        return Text(str(value), style=style if value else "dim")

    table = Table(box=box.SIMPLE_HEAD, header_style="bold", pad_edge=False, expand=False)
    table.add_column("Model", no_wrap=True)
    table.add_column("Prompt", no_wrap=True)
    table.add_column("State", no_wrap=True)
    table.add_column("Originals", no_wrap=True)
    for header in ("Answered", "Failed", "Inter-\nrupted", "Cut\noff"):
        table.add_column(header, justify="right")
    table.add_column("Retries\ncut/5xx/lost/pdx", justify="center", no_wrap=True)
    table.add_column("Coins", justify="right")
    table.add_column("Est.\nleft", justify="right")
    states = {"done": "[green]done[/]", "in progress": "[cyan]started[/]", "not started": "[dim]not started[/]"}
    for index, (row, estimate) in enumerate(zip(rows, estimates)):
        is_optional = bool(optional and optional[index])
        model, prompt = short_name(row["run"])
        left = 0.0 if row["state"] == "done" else max(0.0, (limit - row["originals"]) * estimate)
        bar = Table.grid(padding=(0, 1))
        bar.add_row(
            ProgressBar(total=limit, completed=row["originals"], width=12,
                        complete_style="green" if row["state"] == "done" else "cyan", finished_style="green"),
            Text(f'{row["originals"]}/{limit}'),
        )
        table.add_row(
            Text(model + (" (opt)" if is_optional else ""), style="dim" if is_optional else "bold"),
            Text(prompt, style="dim" if is_optional else ""),
            "[bold cyan]sending[/]" if row["sending"] else states.get(row["state"], row["state"]), bar,
            count(row["answered"], "green"), count(row["failed"], "bold red"),
            count(row["interrupted"], "yellow"), count(row["cut_off_now"], "yellow"),
            Text("/".join(str(row[k]) for k in RETRY_KEYS), style="" if any(row[k] for k in RETRY_KEYS) else "dim"),
            Text(f'{row["coins"]:.2f}'), Text(f"{left:.2f}", style="dim"),
        )
    core = [row for index, row in enumerate(rows) if not (optional and optional[index])]
    done = sum(row["state"] == "done" for row in core)
    sent = sum(row["originals"] for row in core)
    total_coins = sum(row["coins"] for row in rows)
    overall = Table.grid(padding=(0, 1))
    overall.add_row(
        Text("Core runs", style="bold"), ProgressBar(total=max(1, len(core) * limit), completed=sent, width=30),
        Text(f"{sent}/{len(core) * limit} admissions, {done}/{len(core)} runs done"),
    )
    lowered = status.lower()
    style = ("bold red" if lowered.startswith("stopped") else "yellow" if lowered.startswith(("paused", "balance"))
             else "bold green" if "done" in lowered.split(".")[0] else "default")
    parts = [
        Text.assemble((heading + " ", "bold"), (person, "bold magenta"), (f"   {time.strftime('%H:%M:%S')}", "dim")),
        table, overall, Text.assemble("Coins spent on these runs so far: ", (f"{total_coins:.2f}", "bold")),
    ]
    if optional and any(optional):
        parts.append(Text("Optional runs start only with --optional, after every core run is done.", style="dim"))
    parts += [Text(""), Text(status, style=style)]
    return Group(*parts)


def _rich_console():
    """A rich Console, or None if rich is not installed or disabled (FINAL_RUNS_PLAIN=1) or output is not a terminal."""
    if os.environ.get("FINAL_RUNS_PLAIN") or not sys.stdout.isatty():
        return None
    try:
        from rich.console import Console
    except ImportError:
        return None
    return Console()


class Display:
    """Draws the table: live in place with rich when available, else the plain table with a screen clear."""

    def __init__(self) -> None:
        self.console = _rich_console()
        self.live = None

    def render(self, *args, **kwargs):
        return render_rich(*args, **kwargs) if self.console else render_table(*args, **kwargs)

    def show(self, content) -> None:
        if self.console is None:
            sys.stdout.write(("\x1b[2J\x1b[H" if sys.stdout.isatty() else "") + content + "\n")
            sys.stdout.flush()
        elif self.live is not None:
            self.live.update(content, refresh=True)
        else:
            self.console.print(content)

    @contextlib.contextmanager
    def updating(self):
        """Redraw in place (no flicker) while the runs go; the last table stays on screen."""
        if self.console is None:
            yield
            return
        from rich.live import Live

        with Live(console=self.console, auto_refresh=False, transient=False) as live:
            self.live = live
            try:
                yield
            finally:
                self.live = None


def last_line(log: Path) -> str:
    lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
             if line.startswith(("Run ", "Preflight", "Spent")) or "Traceback" in line]
    return lines[-1] if lines else "(no message; see the log)"


def run_step(command: list[str], log: Path, draw) -> int:
    """Run one child process, logging its output, and redraw the table while it works."""
    with log.open("a", encoding="utf-8") as handle:
        handle.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(command[1:3])}\n")
        handle.flush()
        process = subprocess.Popen(command, cwd=REPO_ROOT, stdout=handle, stderr=subprocess.STDOUT)
        while process.poll() is None:
            draw()
            time.sleep(REDRAW_SECONDS)
    return process.returncode


def pipeline_command(plan: dict, key: str, condition: str) -> list[str]:
    """The run_pipeline.py arguments for one assigned run (shared by running and verifying)."""
    model = plan["models"][key]
    return ["--model", model["model"], "--prompt", condition, "--limit", str(plan["limit"]), *model["flags"],
            "--timeout", str(plan["timeout_seconds"]), "--run-name", run_name(key, condition, plan["limit"])]


def differences(expected: dict, actual: dict, prefix: str = "") -> list[str]:
    """Differing values as dotted paths: every expected key, plus unexpected keys at any level."""
    found = []
    for key, value in expected.items():
        if isinstance(value, dict) and isinstance(actual.get(key), dict):
            found += differences(value, actual[key], f"{prefix}{key}.")
        elif actual.get(key) != value:
            found.append(f"{prefix}{key}: expected {value!r}, found {actual.get(key)!r}")
    found += [f"{prefix}{key}: not in the plan" for key in actual if key not in expected]
    return found


def expected_manifests(plan: dict, key: str, condition: str, samples: list[dict]) -> dict[str, dict]:
    """What run_pipeline.py pins for this run, built through its own argument parsing."""
    import run_pipeline

    args = run_pipeline.parse_args(pipeline_command(plan, key, condition))
    settings = args.inference_settings
    retry_cap = args.retry_max_tokens or args.max_tokens
    manifests = {
        "manifest.json": {
            "model": args.model, "condition": condition, "request_budget": args.limit,
            "prompt_sha256": sha256_text(PROMPTS[condition]),
            "samples_sha256": sha256_text(json.dumps(samples, sort_keys=True, ensure_ascii=False)),
            "settings": {**settings, "max_tokens": args.max_tokens},
        },
        "retry_manifest.json": {"trigger": "finish_reason == length", "max_attempts": args.max_attempts,
                                **retry_settings(settings, retry_cap)},
    }
    if args.transport_retries:
        manifests["transport_retry_manifest.json"] = {
            "trigger": TRANSPORT_RETRY_TRIGGER, "max_transport_retries": args.transport_retries,
            **settings, "max_tokens": args.max_tokens,
        }
    if args.server_error_retries:
        manifests["server_retry_manifest.json"] = {
            "trigger": SERVER_RETRY_TRIGGER, "max_server_retries": args.server_error_retries,
            **settings, "max_tokens": args.max_tokens,
        }
    return manifests


def verify_run(plan: dict, key: str, condition: str, samples: list[dict], validator: CodeValidator) -> dict:
    """Postflight for one run: its pinned settings match the plan, and nothing the retry rules allow is owed."""
    name = run_name(key, condition, plan["limit"])
    run_dir = RUNS / name
    report = {"run": name, "mismatches": [], "incomplete": [], "notes": []}
    if not (run_dir / "manifest.json").exists():
        report["incomplete"].append("not started here (or the folder has not been received)")
        return report
    for file, expected in expected_manifests(plan, key, condition, samples).items():
        path = run_dir / file
        if not path.exists():
            report["incomplete"].append(f"{file} missing")
            continue
        actual = json.loads(path.read_text(encoding="utf-8"))
        if file == "manifest.json":  # it also records fixed fields (comparison text, retry flag) not set by the plan
            actual = {k: actual.get(k) for k in expected}
        report["mismatches"] += [f"{file}: {d}" for d in differences(expected, actual)]
    for extra in ("feedback_manifest.json", "rerun_manifest.json"):
        if (run_dir / extra).exists():
            report["mismatches"].append(f"{extra} present: this run used an option the plan does not")
    if report["mismatches"]:
        return report

    attempts, originals = read_events(run_dir, plan["limit"])
    if len(attempts) < plan["limit"]:
        report["incomplete"].append(f"{len(attempts)}/{plan['limit']} originals attempted")
    transport_path = run_dir / "transport_retry_manifest.json"
    transport_max = (json.loads(transport_path.read_text(encoding="utf-8"))["max_transport_retries"]
                     if transport_path.exists() else 0)
    if transport_max and pending_transport_retries(samples, attempts, originals, run_dir, transport_max):
        report["incomplete"].append("lost-request retries still owed")
    after_server, resends = merge_resends(run_dir, attempts, originals)
    server_path = run_dir / "server_retry_manifest.json"
    server_max = json.loads(server_path.read_text(encoding="utf-8"))["max_server_retries"] if server_path.exists() else 0
    if server_max and pending_server_retries(samples, resends["after_transport"], run_dir, server_max):
        report["incomplete"].append("server-error retries still owed")
    max_attempts = json.loads((run_dir / "retry_manifest.json").read_text(encoding="utf-8"))["max_attempts"]
    if pending_retries(samples, after_server, run_dir, max_attempts):
        report["incomplete"].append("cut-off retries still owed")
    _, retries = read_retries(run_dir)
    scored, _ = merge_retries(after_server, retries)
    invalid = {s for s, o in scored.items() if has_invalid_principal(o, validator)}
    feedback_dir = RUNS / f"{name}__pdx_feedback"
    if invalid:
        if not (feedback_dir / "feedback_manifest.json").exists():
            report["incomplete"].append(f"principal retry not run ({len(invalid)} invalid principals)")
        else:
            pinned = json.loads((feedback_dir / "feedback_manifest.json").read_text(encoding="utf-8"))
            if pinned.get("source_run") != name or pinned.get("template_sha256") != template_sha256():
                report["mismatches"].append("principal retry manifest does not match this run or the current template")
            owed = invalid - read_feedback(feedback_dir)[0]
            if owed:
                report["incomplete"].append(f"principal retry owed for {len(owed)} admissions")
    interrupted = sum(sample not in scored for sample in attempts)
    failed = sum(o.get("result") is None for o in scored.values())
    if interrupted or failed:
        report["notes"].append(f"{failed} failed and {interrupted} interrupted requests (kept as failures by the rules)")
    reports = [name] + ([f"{name}__pdx_feedback"] if invalid else [])
    for folder in reports:
        if not (REPO_ROOT / "results" / "pipeline" / folder / "summary.json").exists():
            report["notes"].append(f"no aggregate report in results/pipeline/{folder} (rebuild with --group-only)")
    return report


def verify(plan: dict) -> int:
    """Check every planned run on this machine. Exit 0: all complete and matching; 1: a mismatch;
    3: no mismatch, but some core run is not started, not received or unfinished. An optional run that has
    not started here is listed but changes nothing; once started, it is checked like a core run."""
    validator = CodeValidator(load_order_file(REPO_ROOT / "reference" / "icd10cm_order_2026.txt"), {})
    samples = load_samples(DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl",
                           DERIVED_ROOT / "llm_eval" / "llm_references.jsonl", plan["limit"])
    worst = "OK"
    rank = {"OK": 0, "INCOMPLETE": 1, "MISMATCH": 2}
    people = list(dict.fromkeys([*plan["people"], *plan.get("optional", {})]))
    for person in people:
        for key, condition, optional in assignments(plan, person):
            report = verify_run(plan, key, condition, samples, validator)
            state = "MISMATCH" if report["mismatches"] else "INCOMPLETE" if report["incomplete"] else "OK"
            if optional and not (RUNS / report["run"] / "manifest.json").exists():
                print(f"{'SKIPPED':10} {report['run']}  ({person}, optional, not started here)")
                continue
            worst = max(worst, state, key=rank.get)
            print(f"{state:10} {report['run']}  ({person}{', optional' if optional else ''})")
            for line in report["mismatches"] + report["incomplete"] + report["notes"]:
                print(f"           - {line}")
    print()
    print({"OK": "All planned runs are complete and match the plan.",
           "INCOMPLETE": "No mismatches; some runs are unfinished or not received yet.",
           "MISMATCH": "MISMATCH: a run's settings differ from the plan. Do not analyze it until resolved."}[worst])
    return {"OK": 0, "INCOMPLETE": 3, "MISMATCH": 1}[worst]


def keep_awake() -> None:
    """Ask the OS not to idle-sleep while this process runs (released automatically when it exits).

    A request in flight when the computer sleeps usually times out or loses its connection: an original is then
    re-sent once (perhaps paying twice), a retry is lost. This prevents idle sleep only: closing a laptop lid or
    choosing Sleep still sleeps. Windows and macOS; elsewhere it does nothing.
    """
    try:
        if os.name == "nt":
            import ctypes

            es_continuous, es_system_required = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)
        elif sys.platform == "darwin":
            subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, AttributeError):
        pass


@contextlib.contextmanager
def _quiet():
    """Silence this process's and its children's stdout/stderr (file descriptors 1 and 2)."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    with open(os.devnull, "w") as null:
        os.dup2(null.fileno(), 1)
        os.dup2(null.fileno(), 2)
        try:
            yield
        finally:
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            os.close(saved[0])
            os.close(saved[1])


def _java_major(tool: str) -> int | None:
    """Major version of `java` or `javac` on PATH, or None if missing. Both print e.g. 'javac 17.0.9'."""
    try:
        result = subprocess.run([tool, "-version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for word in (result.stdout + result.stderr).replace('"', " ").split():
        head = word.split(".")[0]
        if head.isdigit():
            major = int(head)
            return int(word.split(".")[1]) if major == 1 and "." in word else major  # old '1.8' style
    return None


def check(plan: dict, person: str) -> int:
    """Environment check for one person's runs, without any generation request. Exit 0 if all pass, else 1.

    Prints statuses, versions and counts only: never the key, a note, a code or an identifier.
    """
    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str = "") -> bool:
        results.append((name, ok, detail))
        print(f"{'OK' if ok else 'FAIL':5} {name}{'  ' + detail if detail else ''}", flush=True)
        return ok

    record("Python 3.10 or newer", sys.version_info >= (3, 10), sys.version.split()[0])
    try:
        import run_pipeline  # noqa: F401  (imports everything a run needs: openai, pandas, ...)
        record("Python packages", True)
    except ImportError as error:
        record("Python packages", False, f"{error} (python -m pip install pandas numpy openai pytest rich)")
    try:
        import rich  # noqa: F401
        record("rich (colored progress table)", True)
    except ImportError:
        record("rich (colored progress table)", True, "not installed: plain table (optional: python -m pip install rich)")

    git = subprocess.run(["git", "status", "--porcelain", "--", "src", "scripts", "configs", "reference"],
                         cwd=REPO_ROOT, capture_output=True, text=True)
    changed = [line for line in git.stdout.splitlines() if not line.startswith("??")]
    record("No local edits to code, configs or reference files", git.returncode == 0 and not changed,
           f"{len(changed)} changed file(s); undo them or ask before running" if changed else "")
    record("Plan is locked", is_locked(plan), "" if is_locked(plan) else "run git pull")

    java, javac = _java_major("java"), _java_major("javac")
    record("java 17 or newer", (java or 0) >= 17, f"found {java}" if java else "not found on PATH")
    record("javac 17 or newer", (javac or 0) >= 17, f"found {javac}" if javac else "not found on PATH (install a JDK, not a JRE)")

    preflight = subprocess.run([sys.executable, "scripts/preflight.py"], cwd=REPO_ROOT, capture_output=True, text=True)
    summary = [line for line in preflight.stdout.splitlines() if line.startswith("Preflight")]
    record("Preflight (MIMIC files, CMS files, prompts, samples)", preflight.returncode == 0,
           summary[-1] if summary else "see python scripts/preflight.py")

    if (javac or 0) >= 17 and (java or 0) >= 17 and preflight.returncode == 0:
        # Groups MIMIC's own codes for the first 5 admissions; row-level files stay in derived data.
        from evaluation.drg_pilot import prepare_reference_claims, read_grouper_output
        from grouper.cms import compile_adapter, run_grouper

        work = DERIVED_ROOT / "llm_eval" / "env_check"
        library = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        try:
            samples = load_samples(DERIVED_ROOT / "llm_eval" / "llm_inputs.jsonl",
                                   DERIVED_ROOT / "llm_eval" / "llm_references.jsonl", 5)
            with _quiet():  # Java's logging and deprecation warnings are harmless noise here
                compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", work / "classes", library)
                prepare_reference_claims(samples, work / "claims.tsv")
                run_grouper(work / "classes", library, work / "claims.tsv", work / "grouped.tsv")
            grouped = read_grouper_output(work / "grouped.tsv")
            ok = sum(row.get("return_code") == "OK" for row in grouped.values())
            record("CMS grouper runs", ok == len(samples), f"{ok} of {len(samples)} test claims grouped")
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            record("CMS grouper runs", False, type(error).__name__)
    else:
        record("CMS grouper runs", False, "skipped: needs java, javac and a passing preflight")

    try:
        from llm.lumen_client import get_client

        client = get_client()
        record("Lumen key set (.env or LUMEN_API_KEY)", True)
    except Exception as error:  # noqa: BLE001  (the message never contains the key)
        record("Lumen key set (.env or LUMEN_API_KEY)", False, type(error).__name__)
        client = None
    if client is not None:
        try:
            available = {model.id for model in client.models.list().data}  # listing models is free
            record("Lumen connection", True, f"{len(available)} models listed")
            people = list(plan["people"]) if person == "all" else [person]
            needed = sorted({plan["models"][key]["model"] for p in people for key, _, _ in assignments(plan, p)})
            for model in needed:
                optional = all(opt for p in people for key, _, opt in assignments(plan, p)
                               if plan["models"][key]["model"] == model)
                record(f"Model available: {model}{' (optional runs)' if optional else ''}", model in available,
                       "" if model in available else "enable it in Lumen -> Profile -> Models")
        except Exception as error:  # noqa: BLE001
            record("Lumen connection", False, type(error).__name__)

    failed = [name for name, ok, _ in results if not ok]
    print()
    print("All checks passed. No requests were sent." if not failed else
          f"{len(failed)} check(s) failed. Fix them before running; no requests were sent.")
    return 0 if not failed else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("person", help="Your name as listed in configs/final_runs.json.")
    parser.add_argument("--balance", type=float, help="Coins you can spend now (at most your Lumen balance).")
    parser.add_argument("--status", action="store_true", help="Show progress only; make no requests.")
    parser.add_argument("--optional", action="store_true",
                        help="After your core runs, also run your optional runs (extra models, if time and coins allow).")
    parser.add_argument("--verify", action="store_true",
                        help="Postflight of every planned run on this machine, received folders included: settings "
                             "match the plan and nothing is still owed. Use 'all' as the person. No requests.")
    parser.add_argument("--check", action="store_true",
                        help="Check this machine before your first run: Python packages, Java, preflight, a test "
                             "grouping, your Lumen key and access to your models. No generation requests.")
    args = parser.parse_args()
    if os.name == "nt":
        os.system("")  # enables ANSI redraws in Windows terminals

    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    if args.verify:
        sys.exit(verify(plan))
    if args.check:
        if args.person != "all" and args.person not in plan["people"]:
            parser.error(f"unknown person; choose from {', '.join(plan['people'])} or all")
        sys.exit(check(plan, args.person))
    prices = json.loads(PRICES.read_text(encoding="utf-8"))["models"]
    if args.person not in plan["people"]:
        parser.error(f"unknown person; choose from {', '.join(plan['people'])}")
    limit = plan["limit"]
    # The table always lists optional runs; they are only started with --optional.
    shown = [(key, condition, run_name(key, condition, limit), optional)
             for key, condition, optional in assignments(plan, args.person)]
    assigned = [(key, condition, name) for key, condition, name, optional in shown if args.optional or not optional]
    price = {key: tuple(prices[plan["models"][key]["model"]]) for key, _, _, _ in shown}
    estimates = [plan["models"][key]["coins_per_admission"] for key, _, _, _ in shown]
    flags = [optional for *_, optional in shown]

    def rows() -> list[dict]:
        return [progress(name, limit, price[key]) for key, _, name, _ in shown]

    display = Display()

    def table(status: str):
        return display.render(args.person, rows(), status, limit, estimates, flags)

    redraw = display.show
    if args.status:
        redraw(table(plan["status"]))
        return
    if not is_locked(plan):
        parser.error("the plan is not locked yet (configs/final_runs.json status starts with PROVISIONAL); "
                     "no final-run requests are sent until it is. --status and --verify still work.")
    if args.balance is None or args.balance <= 0:
        parser.error("--balance is required: the coins you can spend now, at most your Lumen balance")

    keep_awake()
    with display.updating():
        run_all(args, plan, assigned, flags, limit, price, rows, table, redraw)


def run_all(args, plan, assigned, flags, limit, price, rows, table, redraw) -> None:
    """Run each assigned run in order (coding, then the principal retry), redrawing the table as they go."""
    spent_before = sum(row["coins"] for row in rows())
    message = "Starting."

    def remaining() -> float:
        return args.balance - (sum(row["coins"] for row in rows()) - spent_before)

    for key, condition, name in assigned:
        if progress(name, limit, price[key])["state"] == "done":
            continue
        model = plan["models"][key]
        (RUNS / name).mkdir(parents=True, exist_ok=True)
        log = RUNS / name / "final_runs.log"
        steps = (
            ("coding", [sys.executable, "scripts/run_pipeline.py", *pipeline_command(plan, key, condition)]),
            ("principal retry", [sys.executable, "scripts/rerun_invalid_principals.py",
                                 "--run-template", run_name(key, "{condition}", limit), "--conditions", condition,
                                 "--limit", str(limit), "--timeout", str(plan["timeout_seconds"])]),
        )
        for label, command in steps:
            budget = remaining()
            if budget <= 0.05:
                redraw(table("Balance used up. Rerun later with your new balance."))
                sys.exit(3)
            message = f"{name}: {label} (up to {budget:.2f} coins left this session). Log: {log}"
            code = run_step([*command, "--max-coins", f"{budget:.2f}"], log,
                            lambda: redraw(table(message)))
            if code == 3:
                redraw(table(f"Paused: {last_line(log)}\nRerun the same command later."))
                sys.exit(3)
            if code != 0:
                redraw(table(f"Stopped ({label}, exit {code}): {last_line(log)}\n"
                              f"Nothing is lost. Check the log, fix the cause, then rerun."))
                sys.exit(code)
        # Write then rename, so a shutdown mid-write cannot leave a broken state file.
        partial = RUNS / name / (STATE_FILE + ".tmp")
        partial.write_text(json.dumps({"done": True, "finished": time.strftime("%Y-%m-%d %H:%M")}) + "\n",
                           encoding="utf-8")
        os.replace(partial, RUNS / name / STATE_FILE)
    done = "All assigned runs are done." if args.optional or not any(flags) else (
        "All core runs are done. If time and coins allow, rerun with --optional for your optional runs.")
    redraw(table(f"{done} Share the run folders as AGENTS.md describes."))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Everything finished is saved; rerun the same command to continue.")
        sys.exit(130)
