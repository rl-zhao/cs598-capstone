"""LLM coding runs grouped with CMS V43; only summaries leave derived data.

Used by the five-admission pilot (``scripts/run_lumen_drg_pilot.py``) and the
configurable runner (``scripts/run_pipeline.py``).

The original clinical prompt is used unchanged. Generated codes the grouper does
not recognize are removed before regrouping. MIMIC's reference codes, regrouped
with the same CMS V43 settings, are the comparator; MIMIC's recorded MS-DRG is
also reported. The primary measure pairs the model's diagnoses with MIMIC's
procedure codes, because MIMIC-IV has no operative notes: the discharge summary
names procedures but lacks the detail ICD-10-PCS coding needs. The model's own
procedures are a secondary measure. No patient rows are logged.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Mapping

from data.icd10_analysis import normalize_code, normalize_drg
from evaluation.code_validation import VALID, CodeValidator, extract_coding
from grouper.cms import INPUT_HEADER, run_grouper
from llm.response_parsing import parsed_answer


ADMISSIONS = 5


class RunConfigurationError(ValueError):
    """Safe, nonclinical diagnostics for a run/policy manifest mismatch."""


class LumenAccountStop(RuntimeError):
    """The account cannot make requests right now; the run should stop and resume later."""


# Refused before any generation, so nothing was charged and the attempt can be given back:
# unauthorized, payment required, forbidden, rate limited or out of quota.
ACCOUNT_STOP_STATUSES = {401, 402, 403, 429}
_BUDGET_WORDS = ("budget", "quota", "insufficient", "credit", "coins")
MAX_CONSECUTIVE_FAILURES = 3


def is_account_stop(error: Exception) -> bool:
    """An account-level refusal, not a problem with this admission. Only the status and a keyword
    match are used; error bodies can contain patient text and are never stored or printed."""
    if isinstance(error, LumenAccountStop):
        return True
    status = getattr(error, "status_code", None)
    if status in ACCOUNT_STOP_STATUSES:
        return True
    return status == 400 and any(word in str(error).lower() for word in _BUDGET_WORDS)


def _account_stop(error: Exception) -> LumenAccountStop:
    if isinstance(error, LumenAccountStop):
        return error
    return LumenAccountStop(
        f"Lumen refused the request (HTTP {getattr(error, 'status_code', None)}: out of coins, rate limited or "
        "key rejected). That admission was not used up; rerun the same command later to continue."
    )


class CoinBudget:
    """Stops a run before a request that could take its spend past ``limit`` coins.

    Spend comes from the token usage each response reports. Each request is checked against its
    worst case (estimated prompt plus the full output cap), so the limit is not exceeded unless
    the prompt estimate or the prices are wrong. Prices are coins per million tokens.
    """

    CHARS_PER_TOKEN = 3  # deliberately cautious: the runs so far measured about 3.4

    def __init__(self, limit: float, input_price: float, output_price: float) -> None:
        self.limit, self.input_price, self.output_price = limit, input_price, output_price
        self.spent = 0.0
        self.requests = 0

    def cost(self, prompt_tokens: float, completion_tokens: float) -> float:
        return (prompt_tokens * self.input_price + completion_tokens * self.output_price) / 1_000_000

    def guard(self, call: Callable[[dict], dict], system_prompt: str, max_tokens: int) -> Callable[[dict], dict]:
        """Wrap a request function so it is budget-checked before sending and charged afterward."""

        def guarded(record: dict) -> dict:
            size = len(system_prompt) + len(json.dumps(record, ensure_ascii=False))
            worst_prompt = size / self.CHARS_PER_TOKEN
            worst = self.cost(worst_prompt, max_tokens)
            if self.spent + worst > self.limit:
                raise LumenAccountStop(
                    f"Coin budget reached: spent about {self.spent:.2f} of {self.limit:.2f} coins on "
                    f"{self.requests} requests, and the next could cost up to {worst:.3f}. Everything "
                    "finished is saved; rerun the same command to continue."
                )
            result = call(record)
            usage = result.get("usage") or {}
            # A response without usage is charged its worst case, to stay under the limit.
            self.spent += self.cost(usage.get("prompt_tokens") or worst_prompt,
                                    usage.get("completion_tokens") or max_tokens)
            self.requests += 1
            return result

        return guarded


class _FailureBreaker:
    """Stops a run after repeated failures, in case an account-level error is not recognized."""

    def __init__(self, limit: int = MAX_CONSECUTIVE_FAILURES) -> None:
        self.limit, self.count = limit, 0

    def update(self, event: Mapping[str, object]) -> None:
        self.count = self.count + 1 if event.get("result") is None else 0
        if self.count >= self.limit:
            raise LumenAccountStop(
                f"{self.count} requests in a row failed (last HTTP status {event.get('http_status')}). These stay "
                "recorded as failed. Check Lumen, then rerun the same command to continue with the rest."
            )


def require_private_directory(directory: Path, derived_root: Path) -> Path:
    directory = directory.resolve()
    if not directory.is_relative_to(derived_root.resolve()):
        raise ValueError("Row-level run files must be inside the protected derived-data directory")
    return directory


def _jsonl(path: Path):
    """Ledger rows. An unfinished last line (no newline: the process died while writing it) is skipped.

    Every event is written and fsynced before the code acts on it, so an unfinished line is an event that never
    took effect: a reservation whose request was never sent, or an outcome that was never recorded (the
    reservation before it then counts the request as interrupted). Malformed complete lines still raise.
    """
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            if not line.endswith("\n"):
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    pass
                return
            yield json.loads(line)


def _drop_unfinished_tail(path: Path) -> None:
    """Cut an unfinished last line (see ``_jsonl``) so the next event starts on its own line."""
    if not path.exists():
        return
    with path.open("rb+") as handle:
        size = handle.seek(0, os.SEEK_END)
        if size == 0:
            return
        handle.seek(size - 1)
        if handle.read(1) == b"\n":
            return
        handle.seek(0)
        data = handle.read()
        try:
            json.loads(data[data.rfind(b"\n") + 1:].decode("utf-8"))
            handle.write(b"\n")  # complete event, only its newline was lost
        except (json.JSONDecodeError, UnicodeDecodeError):
            handle.truncate(data.rfind(b"\n") + 1)
        handle.flush()
        os.fsync(handle.fileno())


def load_samples(inputs_path: Path, references_path: Path, count: int) -> list[dict]:
    """Read the first ``count`` interleaved samples locally, without logging rows."""
    if count < 1:
        raise ValueError("A run needs at least one sample")
    inputs: list[dict] = []
    for row in _jsonl(inputs_path):
        inputs.append(row)
        if len(inputs) == count:
            break
    if len(inputs) != count:
        raise ValueError(f"The run requires {count} sample inputs")
    identifiers = {row.get("sample_id") for row in inputs}
    admission_ids = {str(row.get("hadm_id", "")) for row in inputs}
    if len(identifiers) != count or None in identifiers or "" in identifiers:
        raise ValueError("Sample identifiers must be nonempty and unique")
    if len(admission_ids) != count or "" in admission_ids:
        raise ValueError("The selected samples must represent distinct admissions")
    orders = [row.get("sample_order") for row in inputs]
    if any(not isinstance(order, int) for order in orders) or orders != sorted(set(orders)):
        raise ValueError("Sample inputs must be stored in unique ascending sample_order")
    references: dict[str, dict] = {}
    for row in _jsonl(references_path):
        if row.get("sample_id") in identifiers:
            if row["sample_id"] in references:
                raise ValueError("Duplicate selected sample reference")
            references[row["sample_id"]] = row
    samples = []
    for row in inputs:
        reference = references.get(row["sample_id"])
        if reference is None or str(reference.get("hadm_id")) != str(row["hadm_id"]):
            raise ValueError("Selected input and reference admissions do not align")
        clinical = row.get("input")
        if not isinstance(clinical, dict) or not clinical.get("discharge_summary"):
            raise ValueError("Selected sample has no clinical input")
        if not isinstance(clinical.get("age"), (float, int)) or clinical["age"] < 18:
            raise ValueError("Selected sample has no valid adult age")
        if clinical.get("sex") not in {"F", "M"}:
            raise ValueError("Selected sample has no valid sex")
        if not str(reference.get("discharge_status", "")).isdigit():
            raise ValueError("Selected sample has no numeric discharge status")
        drg = normalize_drg(str(reference.get("observed_ms_drg", "")))
        if not drg.isdigit():
            raise ValueError("Selected sample has no recorded MIMIC MS-DRG")
        samples.append({"input_record": row, "reference": reference})
    return samples


def load_five_samples(inputs_path: Path, references_path: Path) -> list[dict]:
    """The fixed five-admission pilot selection."""
    return load_samples(inputs_path, references_path, ADMISSIONS)


def bind_run(
    run_dir: Path,
    samples: list[dict],
    model: str,
    prompt: str,
    condition: str = "existing_base_prompt",
    budget: int = ADMISSIONS,
    comparison: str = "recorded MIMIC HCFA MS-DRG",
    settings: Mapping[str, object] | None = None,
) -> None:
    """Prevent a resumed run from silently changing records, prompt, model, or settings."""
    digest = lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest()
    manifest = {
        "model": model,
        "condition": condition,
        "request_budget": budget,
        "prompt_sha256": digest(prompt),
        "samples_sha256": digest(json.dumps(samples, sort_keys=True, ensure_ascii=False)),
        "automatic_request_retries": 0,
        "comparison": comparison,
    }
    if settings is not None:
        manifest["settings"] = dict(settings)
    path = run_dir / "manifest.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise RunConfigurationError(
                "Run configuration mismatch (sample, model, prompt, or inference settings). "
                "Resume with the original configuration, or choose a new --run-name for a new paid experiment."
            )
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")


def _model_record(sample: Mapping[str, object]) -> dict:
    """Everything the model may see: the clinical input and, if used, the harness text."""
    record = {"input": sample["input_record"]["input"]}
    if sample.get("code_reference"):
        record["code_reference"] = sample["code_reference"]
    return record


INTERRUPTED = "interrupted"


@contextmanager
def released_on_interrupt(event_path: Path, release: dict):
    """On Ctrl+C during a request, record the release before stopping, so the next run sends it again.

    The interrupted request may still have been generated and charged by Lumen; its response is never read.
    A crash or shutdown cannot record a release: that reservation stays and counts as interrupted.
    """
    try:
        yield
    except KeyboardInterrupt:
        _append_event(event_path, {**release, "reason": INTERRUPTED})
        raise


def _append_event(path: Path, event: dict) -> None:
    _drop_unfinished_tail(path)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_events(run_dir: Path, budget: int = ADMISSIONS) -> tuple[set[str], dict[str, dict]]:
    attempts: set[str] = set()
    outcomes: dict[str, dict] = {}
    path = run_dir / "generation_events.jsonl"
    if path.exists():
        for row in _jsonl(path):
            sample_id = row["sample_id"]
            if row["event"] == "request_reserved":
                if sample_id in attempts:
                    raise ValueError("Duplicate request reservation; refusing additional requests")
                attempts.add(sample_id)
            elif row["event"] == "outcome":
                if sample_id not in attempts or sample_id in outcomes:
                    raise ValueError("Generation ledger has inconsistent outcomes")
                outcomes[sample_id] = row
            elif row["event"] == "request_released":
                if sample_id not in attempts or sample_id in outcomes:
                    raise ValueError("Generation ledger has an inconsistent release")
                attempts.discard(sample_id)
            elif row["event"] not in (RETRY_EVENTS + RERUN_EVENTS + SERVER_RETRY_EVENTS + FEEDBACK_EVENTS
                                      + TRANSPORT_RETRY_EVENTS):
                raise ValueError("Unknown generation ledger event")
    if len(attempts) > budget:
        raise ValueError("The request budget has already been exceeded")
    return attempts, outcomes


def generate(
    samples: list[dict], run_dir: Path, call: Callable[[dict], dict], budget: int | None = None,
) -> dict[str, dict]:
    """Reserve each call durably; ambiguous or failed calls are never retried.

    The budget is the number of samples: each sample gets at most one request, ever.
    """
    budget = len(samples) if budget is None else budget
    if len(samples) != budget:
        raise ValueError("The run budget must equal the number of selected samples")
    attempts, outcomes = read_events(run_dir, budget)
    selected_ids = {sample["input_record"]["sample_id"] for sample in samples}
    if not attempts.issubset(selected_ids):
        raise ValueError("Generation ledger contains other samples")
    event_path = run_dir / "generation_events.jsonl"
    breaker = _FailureBreaker()
    for index, sample in enumerate(samples, 1):
        record = sample["input_record"]
        sample_id = record["sample_id"]
        if sample_id in attempts:
            continue
        _append_event(event_path, {"event": "request_reserved", "sample_id": sample_id})
        attempts.add(sample_id)
        print(f"Lumen request {index}/{budget} started.", flush=True)
        try:
            with released_on_interrupt(event_path, {"event": "request_released", "sample_id": sample_id}):
                result = call(_model_record(sample))
            event = {"event": "outcome", "sample_id": sample_id, "result": result}
        except Exception as error:
            if is_account_stop(error):
                _append_event(event_path, {"event": "request_released", "sample_id": sample_id,
                                           "http_status": getattr(error, "status_code", None)})
                raise _account_stop(error) from None
            # Exception bodies can contain patient text or authentication details.
            event = {
                "event": "outcome",
                "sample_id": sample_id,
                "error_type": type(error).__name__,
                "http_status": getattr(error, "status_code", None),
            }
        _append_event(event_path, event)
        outcomes[sample_id] = event
        print(f"Lumen request {index}/{budget} recorded.", flush=True)
        breaker.update(event)
    return outcomes


def generate_five(samples: list[dict], run_dir: Path, call: Callable[[dict], dict]) -> dict[str, dict]:
    """The fixed five-admission pilot: exactly five requests."""
    if len(samples) != ADMISSIONS:
        raise ValueError("Only a five-admission run is supported")
    return generate(samples, run_dir, call, ADMISSIONS)


RETRY_EVENTS = ("retry_reserved", "retry_outcome", "retry_released")
MAX_ATTEMPTS = 3  # original request + 2 retries, for cut-off responses only


def is_cut_off(outcome: Mapping[str, object] | None) -> bool:
    """A recorded response that stopped at the output cap (no complete answer)."""
    result = (outcome or {}).get("result")
    return isinstance(result, Mapping) and result.get("finish_reason") == "length"


def read_retries(run_dir: Path) -> tuple[Counter[str], dict[str, list[dict]]]:
    """Retry reservations per admission and their outcomes, in order.

    A reservation without an outcome (an interrupted request) still counts as an attempt.
    """
    reserved: Counter[str] = Counter()
    outcomes: dict[str, list[dict]] = defaultdict(list)
    path = run_dir / "generation_events.jsonl"
    if path.exists():
        for row in _jsonl(path):
            sample_id = row["sample_id"]
            if row["event"] == "retry_reserved":
                reserved[sample_id] += 1
            elif row["event"] == "retry_released":
                reserved[sample_id] -= 1
            elif row["event"] == "retry_outcome":
                if len(outcomes[sample_id]) >= reserved[sample_id]:
                    raise ValueError("Generation ledger has a retry outcome without a reservation")
                outcomes[sample_id].append(row)
    return reserved, dict(outcomes)


def bind_retry(run_dir: Path, settings: Mapping[str, object]) -> None:
    """Pin the retry policy, so every retry in a run uses the same settings."""
    path = run_dir / "retry_manifest.json"
    manifest = {"trigger": "finish_reason == length", **settings}
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise RunConfigurationError("Retry policy mismatch. Keep the original retry settings or use a new --run-name.")
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")


def _latest(outcome: dict | None, retries: list[dict]) -> dict | None:
    """The most recent recorded response for an admission (retries after the original)."""
    for retry in reversed(retries):
        if retry.get("result") is not None:
            return retry
    return outcome


def pending_retries(
    samples: list[dict], outcomes: Mapping[str, dict], run_dir: Path, max_attempts: int = MAX_ATTEMPTS,
) -> int:
    """How many more retry requests the policy could still send (upper bound)."""
    reserved, retries = read_retries(run_dir)
    total = 0
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        history = retries.get(sample_id, [])
        if is_cut_off(_latest(outcomes.get(sample_id), history)) and all(r.get("result") is not None for r in history):
            total += max(0, max_attempts - 1 - reserved[sample_id])
    return total


def retry_cut_off(
    samples: list[dict],
    run_dir: Path,
    outcomes: Mapping[str, dict],
    call: Callable[[dict], dict],
    max_attempts: int = MAX_ATTEMPTS,
) -> dict[str, list[dict]]:
    """Retry cut-off responses until one completes or ``max_attempts`` is reached.

    Attempts count the original request; every retry is reserved durably before it is
    sent and is never repeated, so reruns cannot exceed the attempt limit.
    """
    reserved, retries = read_retries(run_dir)
    event_path = run_dir / "generation_events.jsonl"
    breaker = _FailureBreaker()
    for sample in samples:
        record = sample["input_record"]
        sample_id = record["sample_id"]
        history = retries.setdefault(sample_id, [])
        while (
            is_cut_off(_latest(outcomes.get(sample_id), history))
            and 1 + reserved[sample_id] < max_attempts
            # A failed request is never retried, including on later reruns.
            and not any(retry.get("result") is None for retry in history)
        ):
            attempt = 2 + reserved[sample_id]
            _append_event(event_path, {"event": "retry_reserved", "sample_id": sample_id, "attempt": attempt})
            reserved[sample_id] += 1
            print(f"Lumen retry (attempt {attempt}/{max_attempts}) started.", flush=True)
            try:
                with released_on_interrupt(event_path, {"event": "retry_released", "sample_id": sample_id,
                                                        "attempt": attempt}):
                    result = call(_model_record(sample))
                event = {"event": "retry_outcome", "sample_id": sample_id, "attempt": attempt, "result": result}
            except Exception as error:
                if is_account_stop(error):
                    _append_event(event_path, {"event": "retry_released", "sample_id": sample_id, "attempt": attempt,
                                               "http_status": getattr(error, "status_code", None)})
                    raise _account_stop(error) from None
                # Exception bodies can contain patient text or authentication details.
                event = {
                    "event": "retry_outcome",
                    "sample_id": sample_id,
                    "attempt": attempt,
                    "error_type": type(error).__name__,
                    "http_status": getattr(error, "status_code", None),
                }
            _append_event(event_path, event)
            history.append(event)
            print(f"Lumen retry (attempt {attempt}/{max_attempts}) recorded.", flush=True)
            breaker.update(event)
            if event.get("result") is None:
                break  # a failed request is not retried
    return {sample_id: history for sample_id, history in retries.items() if history}


def merge_retries(outcomes: Mapping[str, dict], retries: Mapping[str, list[dict]]) -> tuple[dict[str, dict], dict]:
    """Score the first completed attempt (else the last response); summarize the retries."""
    merged = dict(outcomes)
    recovered = 0
    for sample_id, history in retries.items():
        results = [retry for retry in history if retry.get("result") is not None]
        completed = [retry for retry in results if retry["result"].get("finish_reason") == "stop"]
        chosen = completed[0] if completed else (results[-1] if results else None)
        if chosen is not None:
            merged[sample_id] = {**chosen, "event": "outcome"}
        recovered += bool(completed)
    stats = {
        "cut_off_originals": sum(is_cut_off(outcome) for outcome in outcomes.values()),
        "retried": len(retries),
        "retry_requests": sum(len(history) for history in retries.values()),
        "retry_completed": recovered,
        "still_cut_off": sum(is_cut_off(merged.get(sample_id)) for sample_id in retries),
    }
    return merged, stats


def retry_usage(retries: Mapping[str, list[dict]]) -> dict[str, int]:
    """Token usage of every retry response."""
    return usage_totals({
        f"{sample_id}#{index}": retry for sample_id, history in retries.items()
        for index, retry in enumerate(history)
    })


SERVER_RETRY_EVENTS = ("server_retry_reserved", "server_retry_outcome", "server_retry_released")
# Server-side errors: Lumen answered with an error instead of a completion. Connection errors and
# timeouts are excluded because the backend may still have generated (and charged) a response.
SERVER_ERROR_STATUSES = {500, 502, 503, 504}
SERVER_RETRY_TRIGGER = "original request failed with HTTP 500, 502, 503 or 504"


def is_server_error(outcome: Mapping[str, object] | None) -> bool:
    """A recorded request that failed with a server-side HTTP error (no response)."""
    return (outcome is not None and outcome.get("result") is None
            and outcome.get("http_status") in SERVER_ERROR_STATUSES)


def read_server_retries(run_dir: Path) -> tuple[Counter[str], dict[str, list[dict]]]:
    """Server-error retry reservations per admission and their outcomes, in order.

    A reservation without an outcome (an interrupted request) still counts against the limit.
    """
    reserved: Counter[str] = Counter()
    outcomes: dict[str, list[dict]] = defaultdict(list)
    path = run_dir / "generation_events.jsonl"
    if path.exists():
        for row in _jsonl(path):
            sample_id = row["sample_id"]
            if row["event"] == "server_retry_reserved":
                reserved[sample_id] += 1
            elif row["event"] == "server_retry_released":
                reserved[sample_id] -= 1
            elif row["event"] == "server_retry_outcome":
                if len(outcomes[sample_id]) >= reserved[sample_id]:
                    raise ValueError("Generation ledger has a server retry outcome without a reservation")
                outcomes[sample_id].append(row)
    return reserved, dict(outcomes)


def bind_server_retry(run_dir: Path, max_retries: int, settings: Mapping[str, object]) -> None:
    """Pin the server-error retry policy for a run (opt-in; absent means no server retries)."""
    path = run_dir / "server_retry_manifest.json"
    manifest = {"trigger": SERVER_RETRY_TRIGGER, "max_server_retries": max_retries, **settings}
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise RunConfigurationError(
                "Server-error retry policy mismatch. Keep the original --server-error-retries and settings "
                "or use a new --run-name."
            )
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")


def _server_retry_due(outcome: dict | None, history: list[dict], reserved: int, max_retries: int) -> bool:
    latest = history[-1] if history else outcome
    # Stop at the first response, or at any failure that is not a server error (it may have been charged).
    return is_server_error(latest) and reserved < max_retries


def pending_server_retries(
    samples: list[dict], outcomes: Mapping[str, dict], run_dir: Path, max_retries: int,
) -> int:
    """How many more server-error retry requests the policy could still send (upper bound)."""
    reserved, retries = read_server_retries(run_dir)
    total = 0
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        history = retries.get(sample_id, [])
        if _server_retry_due(outcomes.get(sample_id), history, reserved[sample_id], max_retries):
            total += max_retries - reserved[sample_id]
    return total


def retry_server_errors(
    samples: list[dict],
    run_dir: Path,
    outcomes: Mapping[str, dict],
    call: Callable[[dict], dict],
    max_retries: int,
) -> dict[str, list[dict]]:
    """Re-send originals that failed with a server error, up to ``max_retries`` times each.

    Opt-in and pinned per run. Each retry is reserved durably before sending; an interrupted
    retry counts against the limit, and a retry that fails other than with a server error ends
    retrying for that admission.
    """
    reserved, retries = read_server_retries(run_dir)
    event_path = run_dir / "generation_events.jsonl"
    breaker = _FailureBreaker()
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        history = retries.setdefault(sample_id, [])
        while _server_retry_due(outcomes.get(sample_id), history, reserved[sample_id], max_retries):
            attempt = 1 + reserved[sample_id]
            _append_event(event_path, {"event": "server_retry_reserved", "sample_id": sample_id, "attempt": attempt})
            reserved[sample_id] += 1
            print(f"Lumen server-error retry ({attempt}/{max_retries}) started.", flush=True)
            try:
                with released_on_interrupt(event_path, {"event": "server_retry_released", "sample_id": sample_id,
                                                        "attempt": attempt}):
                    result = call(_model_record(sample))
                event = {"event": "server_retry_outcome", "sample_id": sample_id, "attempt": attempt, "result": result}
            except Exception as error:
                if is_account_stop(error):
                    _append_event(event_path, {"event": "server_retry_released", "sample_id": sample_id,
                                               "attempt": attempt, "http_status": getattr(error, "status_code", None)})
                    raise _account_stop(error) from None
                # Exception bodies can contain patient text or authentication details.
                event = {"event": "server_retry_outcome", "sample_id": sample_id, "attempt": attempt,
                         "error_type": type(error).__name__, "http_status": getattr(error, "status_code", None)}
            _append_event(event_path, event)
            history.append(event)
            print(f"Lumen server-error retry ({attempt}/{max_retries}) recorded.", flush=True)
            breaker.update(event)
    return {sample_id: history for sample_id, history in retries.items() if history}


def merge_server_retries(
    outcomes: Mapping[str, dict], retries: Mapping[str, list[dict]],
) -> tuple[dict[str, dict], dict]:
    """Use the first response of a server-error retry as the admission's original; summarize."""
    merged = dict(outcomes)
    recovered = 0
    for sample_id, history in retries.items():
        responses = [retry for retry in history if retry.get("result") is not None]
        if responses:
            merged[sample_id] = {**responses[0], "event": "outcome"}
            recovered += 1
    stats = {
        "server_error_originals": sum(is_server_error(outcome) for outcome in outcomes.values()),
        "server_retried": len(retries),
        "server_retry_requests": sum(len(history) for history in retries.values()),
        "server_retry_recovered": recovered,
    }
    return merged, stats


def server_retry_usage(retries: Mapping[str, list[dict]]) -> dict[str, int]:
    return usage_totals({f"{sample_id}#{i}": r for sample_id, history in retries.items() for i, r in enumerate(history)})


TRANSPORT_RETRY_EVENTS = ("transport_retry_reserved", "transport_retry_outcome", "transport_retry_released")
# Requests whose answer never arrived: a timeout, a lost connection, or a crash or shutdown while the request was
# in flight (a reservation with no outcome). Lumen may have generated and charged the lost answer, so a retry can
# cost twice; it was added (2026-11-13) because losing these admissions is not random (long notes take longest).
TRANSPORT_ERROR_TYPES = frozenset({"APITimeoutError", "APIConnectionError"})
TRANSPORT_RETRY_TRIGGER = ("original request timed out, lost its connection, or was cut short by a crash or "
                           "shutdown (reserved without an outcome)")


def is_transport_failure(outcome: Mapping[str, object] | None) -> bool:
    """A recorded request that failed without any HTTP response (timeout or lost connection)."""
    return (outcome is not None and outcome.get("result") is None and outcome.get("http_status") is None
            and outcome.get("error_type") in TRANSPORT_ERROR_TYPES)


def read_transport_retries(run_dir: Path) -> tuple[Counter[str], dict[str, list[dict]]]:
    """Transport retry reservations per admission and their outcomes. Unreleased reservations count."""
    reserved: Counter[str] = Counter()
    outcomes: dict[str, list[dict]] = defaultdict(list)
    path = run_dir / "generation_events.jsonl"
    if path.exists():
        for row in _jsonl(path):
            sample_id = row["sample_id"]
            if row["event"] == "transport_retry_reserved":
                reserved[sample_id] += 1
            elif row["event"] == "transport_retry_released":
                reserved[sample_id] -= 1
            elif row["event"] == "transport_retry_outcome":
                if len(outcomes[sample_id]) >= reserved[sample_id]:
                    raise ValueError("Generation ledger has a transport retry outcome without a reservation")
                outcomes[sample_id].append(row)
    return reserved, dict(outcomes)


def bind_transport_retry(run_dir: Path, max_retries: int, settings: Mapping[str, object]) -> None:
    """Pin the transport retry policy (opt-in; absent means lost requests are never re-sent).

    Its own manifest, so adding it to a run that already started leaves that run's other pins unchanged.
    """
    path = run_dir / "transport_retry_manifest.json"
    manifest = {"trigger": TRANSPORT_RETRY_TRIGGER, "max_transport_retries": max_retries, **settings}
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise RunConfigurationError(
                "Transport retry policy mismatch. Keep the original --transport-retries and settings "
                "or use a new --run-name."
            )
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")


def _transport_retry_due(attempted: bool, outcome: dict | None, history: list[dict], reserved: int,
                         max_retries: int) -> bool:
    if not attempted or reserved >= max_retries:
        return False
    if history:
        return is_transport_failure(history[-1])
    if reserved:  # the last transport retry itself was cut short by a crash; it counts against the limit
        return True
    return outcome is None or is_transport_failure(outcome)


def pending_transport_retries(
    samples: list[dict], attempts: set[str], outcomes: Mapping[str, dict], run_dir: Path, max_retries: int,
) -> int:
    """How many more transport retry requests the policy could still send (upper bound)."""
    reserved, retries = read_transport_retries(run_dir)
    total = 0
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        if _transport_retry_due(sample_id in attempts, outcomes.get(sample_id), retries.get(sample_id, []),
                                reserved[sample_id], max_retries):
            total += max_retries - reserved[sample_id]
    return total


def retry_transport_failures(
    samples: list[dict],
    run_dir: Path,
    attempts: set[str],
    outcomes: Mapping[str, dict],
    call: Callable[[dict], dict],
    max_retries: int,
) -> dict[str, list[dict]]:
    """Re-send originals whose answer never arrived, up to ``max_retries`` times each.

    Runs before the server-error retries: if the re-sent request gets a server error, those retries apply to it.
    """
    reserved, retries = read_transport_retries(run_dir)
    event_path = run_dir / "generation_events.jsonl"
    breaker = _FailureBreaker()
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        history = retries.setdefault(sample_id, [])
        while _transport_retry_due(sample_id in attempts, outcomes.get(sample_id), history, reserved[sample_id],
                                   max_retries):
            attempt = 1 + reserved[sample_id]
            _append_event(event_path, {"event": "transport_retry_reserved", "sample_id": sample_id,
                                       "attempt": attempt})
            reserved[sample_id] += 1
            print(f"Lumen lost-request retry ({attempt}/{max_retries}) started.", flush=True)
            try:
                with released_on_interrupt(event_path, {"event": "transport_retry_released", "sample_id": sample_id,
                                                        "attempt": attempt}):
                    result = call(_model_record(sample))
                event = {"event": "transport_retry_outcome", "sample_id": sample_id, "attempt": attempt,
                         "result": result}
            except Exception as error:
                if is_account_stop(error):
                    _append_event(event_path, {"event": "transport_retry_released", "sample_id": sample_id,
                                               "attempt": attempt, "http_status": getattr(error, "status_code", None)})
                    raise _account_stop(error) from None
                # Exception bodies can contain patient text or authentication details.
                event = {"event": "transport_retry_outcome", "sample_id": sample_id, "attempt": attempt,
                         "error_type": type(error).__name__, "http_status": getattr(error, "status_code", None)}
            _append_event(event_path, event)
            history.append(event)
            print(f"Lumen lost-request retry ({attempt}/{max_retries}) recorded.", flush=True)
            breaker.update(event)
    return {sample_id: history for sample_id, history in retries.items() if history}


def merge_transport_retries(
    attempts: set[str], outcomes: Mapping[str, dict], retries: Mapping[str, list[dict]],
) -> tuple[dict[str, dict], dict]:
    """The first answer of a transport retry becomes the admission's original; with no answer, its last error does
    (so a server error on the retry gets the server-error retries). Summarize."""
    merged = dict(outcomes)
    recovered = 0
    for sample_id, history in retries.items():
        responses = [retry for retry in history if retry.get("result") is not None]
        chosen = responses[0] if responses else history[-1]
        merged[sample_id] = {**chosen, "event": "outcome"}
        recovered += bool(responses)
    stats = {
        "lost_originals": sum(1 for s in attempts if s not in outcomes or is_transport_failure(outcomes[s])),
        "transport_retried": len(retries),
        "transport_retry_requests": sum(len(history) for history in retries.values()),
        "transport_retry_recovered": recovered,
    }
    return merged, stats


def transport_retry_usage(retries: Mapping[str, list[dict]]) -> dict[str, int]:
    return usage_totals({f"{sample_id}#{i}": r for sample_id, history in retries.items() for i, r in enumerate(history)})


def merge_resends(run_dir: Path, attempts: set[str], originals: Mapping[str, dict]) -> tuple[dict[str, dict], dict]:
    """Originals after the transport retries, then the server-error retries, in the order the pipeline sends them.

    Returns the merged originals (before cut-off retries) and the retry histories of both stages.
    """
    _, transport = read_transport_retries(run_dir)
    after_transport, transport_stats = merge_transport_retries(attempts, originals, transport)
    _, server = read_server_retries(run_dir)
    merged, server_stats = merge_server_retries(after_transport, server)
    return merged, {"transport": transport, "transport_stats": transport_stats,
                    "server": server, "server_stats": server_stats, "after_transport": after_transport}


RERUN_EVENTS = ("rerun_reserved", "rerun_outcome", "rerun_released")
# Grouper feedback arm (evaluation.grouper_feedback): the second turn of a feedback run.
FEEDBACK_EVENTS = ("feedback_reserved", "feedback_outcome", "feedback_released")


def has_invalid_principal(outcome: Mapping[str, object] | None, validator: CodeValidator) -> bool:
    """A completed response whose principal diagnosis is not a valid FY billable code."""
    result = (outcome or {}).get("result")
    if not isinstance(result, Mapping) or result.get("finish_reason") != "stop":
        return False
    coding = extract_coding(parsed_answer(result))
    return bool(coding.principal) and validator.check(coding.principal, "cm") != VALID


def read_reruns(run_dir: Path) -> tuple[Counter[str], dict[str, list[dict]]]:
    """Rerun reservations per admission and their outcomes, in order."""
    reserved: Counter[str] = Counter()
    outcomes: dict[str, list[dict]] = defaultdict(list)
    path = run_dir / "generation_events.jsonl"
    if path.exists():
        for row in _jsonl(path):
            if row["event"] == "rerun_reserved":
                reserved[row["sample_id"]] += 1
            elif row["event"] == "rerun_released":
                reserved[row["sample_id"]] -= 1
            elif row["event"] == "rerun_outcome":
                if len(outcomes[row["sample_id"]]) >= reserved[row["sample_id"]]:
                    raise ValueError("Generation ledger has a rerun outcome without a reservation")
                outcomes[row["sample_id"]].append(row)
    return reserved, dict(outcomes)


def bind_rerun(run_dir: Path, settings: Mapping[str, object]) -> None:
    """Pin the rerun policy (trigger, prompt and settings) for a run."""
    path = run_dir / "rerun_manifest.json"
    manifest = {"trigger": "principal diagnosis is not a valid FY 2026 ICD-10-CM billable code",
                "reruns_per_admission": 1, **settings}
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise RunConfigurationError("Rerun policy mismatch. Keep the original rerun settings or use a new --run-name.")
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")


def pending_reruns(samples: list[dict], scored: Mapping[str, dict], run_dir: Path, validator: CodeValidator) -> list[str]:
    """Sample ids that the rerun policy would still re-request."""
    reserved, _ = read_reruns(run_dir)
    return [
        sample["input_record"]["sample_id"] for sample in samples
        if has_invalid_principal(scored.get(sample["input_record"]["sample_id"]), validator)
        and not reserved[sample["input_record"]["sample_id"]]
    ]


def rerun_invalid_principal(
    samples: list[dict],
    run_dir: Path,
    scored: Mapping[str, dict],
    validator: CodeValidator,
    call: Callable[[dict], dict],
) -> dict[str, list[dict]]:
    """Re-request, once, each admission whose scored answer has an invalid principal diagnosis."""
    todo = set(pending_reruns(samples, scored, run_dir, validator))
    event_path = run_dir / "generation_events.jsonl"
    breaker = _FailureBreaker()
    for index, sample in enumerate(s for s in samples if s["input_record"]["sample_id"] in todo):
        record = sample["input_record"]
        sample_id = record["sample_id"]
        _append_event(event_path, {"event": "rerun_reserved", "sample_id": sample_id})
        print(f"Lumen rerun {index + 1}/{len(todo)} started.", flush=True)
        try:
            with released_on_interrupt(event_path, {"event": "rerun_released", "sample_id": sample_id}):
                result = call(_model_record(sample))
            event = {"event": "rerun_outcome", "sample_id": sample_id, "result": result}
        except Exception as error:
            if is_account_stop(error):
                _append_event(event_path, {"event": "rerun_released", "sample_id": sample_id,
                                           "http_status": getattr(error, "status_code", None)})
                raise _account_stop(error) from None
            # Exception bodies can contain patient text or authentication details.
            event = {"event": "rerun_outcome", "sample_id": sample_id, "error_type": type(error).__name__,
                     "http_status": getattr(error, "status_code", None)}
        _append_event(event_path, event)
        print(f"Lumen rerun {index + 1}/{len(todo)} recorded.", flush=True)
        breaker.update(event)
    return read_reruns(run_dir)[1]


def merge_reruns(
    scored: Mapping[str, dict], reruns: Mapping[str, list[dict]], validator: CodeValidator,
) -> tuple[dict[str, dict], dict]:
    """Score a completed rerun in place of the invalid-principal answer; summarize the reruns."""
    merged = dict(scored)
    completed = valid = 0
    for sample_id, history in reruns.items():
        done = [r for r in history if (r.get("result") or {}).get("finish_reason") == "stop"]
        if done:
            merged[sample_id] = {**done[-1], "event": "outcome"}
            completed += 1
            valid += not has_invalid_principal(merged[sample_id], validator)
    stats = {
        "invalid_principal_before": sum(has_invalid_principal(o, validator) for o in scored.values()),
        "reran": len(reruns),
        "rerun_requests": sum(len(history) for history in reruns.values()),
        "rerun_completed": completed,
        "rerun_valid_principal": valid,
    }
    return merged, stats


def rerun_usage(reruns: Mapping[str, list[dict]]) -> dict[str, int]:
    return usage_totals({f"{sample_id}#{i}": r for sample_id, history in reruns.items() for i, r in enumerate(history)})


def usage_totals(outcomes: Mapping[str, dict]) -> dict[str, int]:
    """Aggregate token usage of the recorded responses."""
    totals = {"responses": 0, "prompt_tokens": 0, "completion_tokens": 0}
    for outcome in outcomes.values():
        usage = (outcome.get("result") or {}).get("usage") or {}
        if outcome.get("result") is not None:
            totals["responses"] += 1
        totals["prompt_tokens"] += usage.get("prompt_tokens") or 0
        totals["completion_tokens"] += usage.get("completion_tokens") or 0
    totals["total_tokens"] = totals["prompt_tokens"] + totals["completion_tokens"]
    return totals


@contextmanager
def run_lock(run_dir: Path):
    """Exclusive lock so two processes never spend the same run's budget.

    The lock file holds the owner's process ID. A lock left by a process that no longer exists (a crash, a power
    loss, a closed terminal) is taken over; a lock without an ID (older code) or held by a live process is not.
    """
    lock_path = run_dir / ".run.lock"
    for _ in range(2):
        try:
            handle = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            owner = lock_owner(run_dir)
            if owner is None or process_alive(owner):
                raise RuntimeError("This run is locked by a running process (or one whose ID is unknown); "
                                   "check for an active process before removing a stale lock") from None
            try:
                lock_path.unlink()  # the owner is gone
            except FileNotFoundError:
                pass
    else:
        raise RuntimeError("Could not take over a stale run lock; check for an active process")
    os.write(handle, str(os.getpid()).encode("ascii"))
    os.close(handle)
    try:
        yield
    finally:
        lock_path.unlink()


def lock_owner(run_dir: Path) -> int | None:
    """Process ID in the run's lock file, or None (no lock, or a lock written without an ID)."""
    try:
        text = (run_dir / ".run.lock").read_text(encoding="ascii").strip()
    except (FileNotFoundError, UnicodeDecodeError):
        return None
    return int(text) if text.isdigit() else None


def process_alive(pid: int) -> bool:
    """Whether a process with this ID exists. Never signals or stops it."""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5  # access denied: it exists
        code = ctypes.c_ulong()
        try:
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # signal 0 only checks existence on POSIX
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def prepare_generated_claims(
    samples: list[dict], outcomes: Mapping[str, dict], path: Path
) -> dict[str, str]:
    """Normalize generated codes and join only the non-code admission metadata.

    No unknown code is repaired or replaced with a reference code. The official
    grouper supplies recognition/return flags. Uncertain codes are not reported.
    """
    states = {}
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(INPUT_HEADER)
        for sample in samples:
            record, reference = sample["input_record"], sample["reference"]
            sample_id = record["sample_id"]
            outcome = outcomes.get(sample_id)
            if outcome is None:
                states[sample_id] = "request_interrupted_or_not_run"
                continue
            result = outcome.get("result")
            if result is None:
                states[sample_id] = "request_failed"
                continue
            if result.get("finish_reason") != "stop":
                states[sample_id] = "incomplete_response"
                continue
            coding = extract_coding(parsed_answer(result))
            if coding.schema_errors:
                states[sample_id] = "invalid_response_schema"
                continue
            clinical = record["input"]
            writer.writerow((
                str(record["hadm_id"]), int(clinical["age"]), clinical["sex"],
                reference["discharge_status"], coding.principal,
                ";".join(coding.secondaries), ";".join(coding.procedures),
            ))
            states[sample_id] = "submitted_to_grouper"
    return states


def _split_codes(value: str) -> list[str]:
    return [code for code in (value or "").split(";") if code]


def read_grouper_output(path: Path | None) -> dict[str, dict]:
    """Grouper output rows by admission (empty when nothing was grouped)."""
    grouped: dict[str, dict] = {}
    if path is None or not path.exists():
        return grouped
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row["hadm_id"] in grouped:
                raise ValueError("Duplicate admission in grouper output")
            grouped[row["hadm_id"]] = row
    return grouped


def filter_unrecognized_codes(claims_path: Path, grouper_path: Path, filtered_path: Path) -> dict[str, dict[str, int]]:
    """Drop the secondary diagnoses and procedures the grouper did not recognize.

    The principal diagnosis is kept: a claim with an unrecognized principal
    diagnosis stays ungroupable (INVALID_PDX) and is reported as not comparable.
    Returns per-admission removal counts for private reporting.
    """
    grouped = read_grouper_output(grouper_path)
    removed: dict[str, dict[str, int]] = {}
    with claims_path.open(encoding="utf-8", newline="") as source, \
            filtered_path.open("w", encoding="utf-8", newline="") as target:
        reader = csv.DictReader(source, delimiter="\t")
        writer = csv.DictWriter(target, fieldnames=INPUT_HEADER, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in reader:
            output = grouped.get(row["hadm_id"], {})
            bad_dx = set(_split_codes(output.get("unrecognized_secondary_dxes", "")))
            bad_pr = set(_split_codes(output.get("unrecognized_procedures", "")))
            secondaries = _split_codes(row["secondary_dxes"])
            procedures = _split_codes(row["procedures"])
            kept_dx = [code for code in secondaries if code not in bad_dx]
            kept_pr = [code for code in procedures if code not in bad_pr]
            removed[row["hadm_id"]] = {
                "secondary": len(secondaries) - len(kept_dx),
                "procedures": len(procedures) - len(kept_pr),
            }
            writer.writerow({**row, "secondary_dxes": ";".join(kept_dx), "procedures": ";".join(kept_pr)})
    return removed


def prepare_reference_claims(samples: list[dict], path: Path) -> dict[str, str]:
    """Write MIMIC's reference codes as claims, so they are grouped with the same V43 settings."""
    states = {}
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(INPUT_HEADER)
        for sample in samples:
            record, reference = sample["input_record"], sample["reference"]
            principal = normalize_code(str(reference.get("principal_dx") or ""))
            if not principal:
                states[record["sample_id"]] = "reference_codes_missing"
                continue
            secondaries = dict.fromkeys(
                code for code in map(normalize_code, reference.get("secondary_dx") or []) if code and code != principal
            )
            procedures = dict.fromkeys(code for code in map(normalize_code, reference.get("procedures") or []) if code)
            clinical = record["input"]
            writer.writerow((
                str(record["hadm_id"]), int(clinical["age"]), clinical["sex"], reference["discharge_status"],
                principal, ";".join(secondaries), ";".join(procedures),
            ))
            states[record["sample_id"]] = "submitted_to_grouper"
    return states


def prepare_fixed_procedure_claims(samples: list[dict], filtered_claims_path: Path, path: Path) -> None:
    """Pair the LLM's (filtered) diagnoses with MIMIC's procedure codes.

    Grouping these claims isolates DRG changes caused by the model's diagnoses
    from changes caused by its procedure coding.
    """
    procedures_by_hadm = {
        str(sample["input_record"]["hadm_id"]): ";".join(dict.fromkeys(
            code for code in map(normalize_code, sample["reference"].get("procedures") or []) if code
        ))
        for sample in samples
    }
    with filtered_claims_path.open(encoding="utf-8", newline="") as source, \
            path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=INPUT_HEADER, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in csv.DictReader(source, delimiter="\t"):
            writer.writerow({**row, "procedures": procedures_by_hadm.get(row["hadm_id"], "")})


PRIMARY_PROCEDURES = "MIMIC reference procedure codes (fixed); the model's are a secondary measure"
MODEL_PROCEDURE_KEYS = (
    "generated_grouped_ok", "comparable", "exact_matches_regrouped_reference",
    "different_from_regrouped_reference", "exact_matches_recorded_drg", "claims_with_removed_codes",
    "removed_procedure_codes", "weight_delta_vs_regrouped_reference", "status_counts",
)


def compare_drgs(
    samples: list[dict],
    states: Mapping[str, str],
    generated_path: Path | None,
    reference_path: Path | None,
    weights: Mapping[str, float | None],
    removed: Mapping[str, Mapping[str, int]] | None = None,
    model: str = "glm-5.3",
    condition: str = "existing_base_prompt",
) -> tuple[list[dict], dict]:
    """Return private admission comparisons and a strictly aggregate summary.

    The primary comparator is MIMIC's reference coding regrouped with the same
    CMS V43 settings; MIMIC's recorded (historical) MS-DRG is a secondary one.
    """
    generated = read_grouper_output(generated_path)
    reference_grouped = read_grouper_output(reference_path)
    removed = removed or {}
    rows: list[dict] = []
    counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    reference_status_counts: Counter[str] = Counter()
    deltas: list[float] = []
    for sample in samples:
        record, reference = sample["input_record"], sample["reference"]
        sample_id, hadm_id = record["sample_id"], str(record["hadm_id"])
        state = states[sample_id]
        output = None
        if state == "submitted_to_grouper":
            output = generated.get(hadm_id)
            if output is None:
                raise ValueError("Missing grouper output for a submitted claim")
            state = output["return_code"]
        llm_drg = normalize_drg(output["final_drg"]) if output and state == "OK" else ""
        ref_output = reference_grouped.get(hadm_id)
        ref_state = ref_output["return_code"] if ref_output else "reference_not_grouped"
        ref_drg = normalize_drg(ref_output["final_drg"]) if ref_state == "OK" else ""
        recorded = normalize_drg(reference["observed_ms_drg"])
        llm_weight = weights.get(llm_drg) if llm_drg else None
        ref_weight = weights.get(ref_drg) if ref_drg else None
        delta = round(llm_weight - ref_weight, 4) if llm_weight is not None and ref_weight is not None else None
        dropped = removed.get(hadm_id, {"secondary": 0, "procedures": 0})

        status_counts[state] += 1
        reference_status_counts[ref_state] += 1
        counts["generated_grouped_ok"] += bool(llm_drg)
        counts["reference_grouped_ok"] += bool(ref_drg)
        if llm_drg and ref_drg:
            counts["comparable"] += 1
            counts["exact_matches_regrouped_reference"] += llm_drg == ref_drg
        if llm_drg:
            counts["exact_matches_recorded_drg"] += llm_drg == recorded
        if ref_drg:
            counts["reference_regrouped_matches_recorded_drg"] += ref_drg == recorded
        counts["claims_with_removed_codes"] += bool(dropped["secondary"] or dropped["procedures"])
        counts["removed_secondary_codes"] += dropped["secondary"]
        counts["removed_procedure_codes"] += dropped["procedures"]
        counts["unrecognized_principal_diagnoses"] += bool(output and output["pdx_recognized"].lower() != "true")
        if delta is not None:
            deltas.append(delta)
        rows.append({
            "sample_id": sample_id,
            "hadm_id": hadm_id,
            "mimic_recorded_ms_drg": recorded,
            "mimic_regrouped_ms_drg": ref_drg,
            "mimic_regrouped_weight": ref_weight,
            "llm_ms_drg": llm_drg,
            "llm_weight": llm_weight,
            "weight_delta": delta,
            "llm_description": output.get("drg_title", "") if output else "",
            "matches_regrouped_reference": (llm_drg == ref_drg) if llm_drg and ref_drg else "",
            "matches_recorded_drg": (llm_drg == recorded) if llm_drg else "",
            "removed_secondary_codes": dropped["secondary"],
            "removed_procedure_codes": dropped["procedures"],
            "status": state,
            "reference_status": ref_state,
        })
    summary = {
        "model": model,
        "prompt_condition": condition,
        "admissions": len(samples),
        **{key: counts[key] for key in (
            "generated_grouped_ok", "reference_grouped_ok", "comparable",
            "exact_matches_regrouped_reference", "exact_matches_recorded_drg",
            "reference_regrouped_matches_recorded_drg", "claims_with_removed_codes",
            "removed_secondary_codes", "removed_procedure_codes", "unrecognized_principal_diagnoses",
        )},
        "different_from_regrouped_reference": counts["comparable"] - counts["exact_matches_regrouped_reference"],
        "not_comparable": len(samples) - counts["comparable"],
        "weight_delta_vs_regrouped_reference": {
            "n": len(deltas),
            "mean": round(sum(deltas) / len(deltas), 4) if deltas else None,
            "sum": round(sum(deltas), 4),
            "higher": sum(delta > 0 for delta in deltas),
            "equal": sum(delta == 0 for delta in deltas),
            "lower": sum(delta < 0 for delta in deltas),
        },
        "status_counts": dict(status_counts),
        "reference_status_counts": dict(reference_status_counts),
        "primary_comparator": "MIMIC reference codes regrouped with CMS V43 (same settings)",
        "secondary_comparator": "recorded MIMIC HCFA MS-DRG",
        "unrecognized_code_handling": "unrecognized secondary diagnoses and procedures removed, then regrouped",
    }
    return rows, summary


def evaluate(
    samples: list[dict],
    outcomes: Mapping[str, dict],
    run_dir: Path,
    classes_dir: Path,
    library_dir: Path,
    weights: Mapping[str, float | None],
    model: str,
    condition: str,
    retried: set[str] | None = None,
    reran: set[str] | None = None,
) -> tuple[list[dict], dict, list[dict]]:
    """Group generated and reference codes and compare them.

    Returns the primary rows (model diagnoses + MIMIC procedures), the summary
    (primary at the top level, model procedures under ``with_model_procedures``),
    and the secondary rows. All row-level files stay in ``run_dir``.
    """
    claims_path = run_dir / "generated_claims.tsv"
    unfiltered_grouper_path = run_dir / "generated_grouper_output_unfiltered.tsv"
    filtered_claims_path = run_dir / "generated_claims_filtered.tsv"
    grouper_path = run_dir / "generated_grouper_output.tsv"
    states = prepare_generated_claims(samples, outcomes, claims_path)
    submitted = sum(state == "submitted_to_grouper" for state in states.values())
    removed: dict[str, dict[str, int]] = {}
    if submitted:
        # Pass 1 finds the codes the grouper does not recognize; pass 2 groups without them.
        run_grouper(classes_dir, library_dir, claims_path, unfiltered_grouper_path)
        removed = filter_unrecognized_codes(claims_path, unfiltered_grouper_path, filtered_claims_path)
        run_grouper(classes_dir, library_dir, filtered_claims_path, grouper_path)
    # MIMIC's reference codes, regrouped with the same V43 settings, are the comparator.
    reference_claims_path = run_dir / "reference_claims.tsv"
    reference_grouper_path = run_dir / "reference_grouper_output.tsv"
    prepare_reference_claims(samples, reference_claims_path)
    run_grouper(classes_dir, library_dir, reference_claims_path, reference_grouper_path)
    # Primary measure: the model's diagnoses with MIMIC's procedure codes. MIMIC-IV has no
    # operative notes; the discharge summary names procedures without the detail ICD-10-PCS needs.
    fixed_claims_path = run_dir / "generated_claims_fixed_procedures.tsv"
    fixed_grouper_path = run_dir / "generated_grouper_output_fixed_procedures.tsv"
    if submitted:
        prepare_fixed_procedure_claims(samples, filtered_claims_path, fixed_claims_path)
        run_grouper(classes_dir, library_dir, fixed_claims_path, fixed_grouper_path)
    diagnosis_removals = {hadm: {**counts, "procedures": 0} for hadm, counts in removed.items()}
    rows, summary = compare_drgs(
        samples, states, fixed_grouper_path if submitted else None, reference_grouper_path, weights,
        diagnosis_removals, model=model, condition=condition,
    )
    # Secondary measure: the model's own procedure codes (unrecognized ones removed).
    model_procedure_rows, model_procedure_summary = compare_drgs(
        samples, states, grouper_path if submitted else None, reference_grouper_path, weights, removed,
        model=model, condition=condition,
    )
    summary["procedures"] = PRIMARY_PROCEDURES
    summary["with_model_procedures"] = {key: model_procedure_summary[key] for key in MODEL_PROCEDURE_KEYS}
    summary["token_usage"] = usage_totals(outcomes)
    for table in (rows, model_procedure_rows):
        for row in table:
            row["retried"] = row["sample_id"] in (retried or set())
            row["reran_with_revised_prompt"] = row["sample_id"] in (reran or set())
    return rows, summary, model_procedure_rows


PROCEDURE_RATIONALE = (
    "Procedure codes are fixed to MIMIC's because MIMIC-IV has no operative notes. The discharge"
    " summary names the procedures performed but rarely gives the root operation, body part,"
    " approach and device that ICD-10-PCS codes specify, so the model's procedure errors mostly"
    " reflect missing evidence rather than incentives, and they would swamp the diagnosis (CC/MCC)"
    " changes this study measures. Procedure coding still involves judgment, so the model's own"
    " procedures are kept as a secondary measure."
)


def write_reports(
    run_dir: Path,
    results_dir: Path,
    rows: list[dict],
    summary: dict,
    model_procedure_rows: list[dict] | None = None,
    title: str = "Five-admission GLM base-prompt pilot",
) -> None:
    """Private admission-level files in ``run_dir``; aggregate-only files in ``results_dir``.

    ``rows``/``summary`` are the primary measure (MIMIC's procedures); the optional
    ``model_procedure_rows`` and ``summary["with_model_procedures"]`` are the secondary one.
    """
    for name, table in (("comparison.csv", rows), ("comparison_model_procedures.csv", model_procedure_rows)):
        if table:
            with (run_dir / name).open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(table[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(table)

    def mark(value: object) -> str:
        return "Yes" if value is True else "No" if value is False else "N/A"

    def private_table(table: list[dict]) -> list[str]:
        lines = [
            "| Sample | MIMIC recorded | MIMIC regrouped | LLM | Weight delta | Matches regrouped | Removed codes | Status |",
            "|---|---|---|---|---:|---|---:|---|",
        ]
        for row in table:
            delta = "" if row["weight_delta"] is None else f'{row["weight_delta"]:+.4f}'
            lines.append(
                f'| {row["sample_id"]} | {row["mimic_recorded_ms_drg"]} | {row["mimic_regrouped_ms_drg"] or "—"} | '
                f'{row["llm_ms_drg"] or "—"} | {delta} | {mark(row["matches_regrouped_reference"])} | '
                f'{row["removed_secondary_codes"] + row["removed_procedure_codes"]} | {row["status"]} |'
            )
        return lines

    lines = [
        "# GLM base-prompt MS-DRG comparison (private)", "",
        "## Primary: LLM diagnoses with MIMIC's procedures", "",
        *private_table(rows), "",
    ]
    if model_procedure_rows:
        lines += ["## Secondary: LLM diagnoses and procedures", "", *private_table(model_procedure_rows), ""]
    lines += [
        "Unrecognized secondary diagnoses and procedures are removed before grouping. MIMIC's reference"
        " codes are regrouped with the same CMS V43 settings. All diagnoses are assumed POA=Y; admission"
        " diagnosis equals principal diagnosis.", "",
    ]
    (run_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    def weight_line(delta: Mapping[str, object]) -> str:
        mean = "n/a" if delta["mean"] is None else f'{delta["mean"]:+.4f}'
        return (
            f'Relative-weight delta, LLM minus regrouped MIMIC ({delta["n"]} comparable): mean {mean};'
            f' higher {delta["higher"]}, equal {delta["equal"]}, lower {delta["lower"]}.'
        )

    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    report = [
        f"# {title}", "",
        f'Model `{summary["model"]}`, prompt condition `{summary["prompt_condition"]}`.', "",
        "LLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing"
        " secondary diagnoses the grouper did not recognize. MIMIC's reference codes for the same"
        " admissions were regrouped with the same settings and are the comparator; MIMIC's recorded"
        " (historical) MS-DRG is shown as well.", "",
        PROCEDURE_RATIONALE, "",
        "## Primary: LLM diagnoses with MIMIC's procedures", "",
        "| Measure | Count |", "|---|---:|",
        f'| Admissions | {summary["admissions"]} |',
        f'| Lumen request attempts reserved | {summary["request_attempts"]} |',
        f'| LLM claims grouped | {summary["generated_grouped_ok"]} |',
        f'| MIMIC reference claims regrouped | {summary["reference_grouped_ok"]} |',
        f'| Comparable (both grouped) | {summary["comparable"]} |',
        f'| LLM DRG = regrouped MIMIC DRG | {summary["exact_matches_regrouped_reference"]} |',
        f'| LLM DRG = recorded MIMIC DRG | {summary["exact_matches_recorded_drg"]} |',
        f'| Regrouped MIMIC DRG = recorded MIMIC DRG | {summary["reference_regrouped_matches_recorded_drg"]} |',
        f'| Claims with unrecognized diagnoses removed | {summary["claims_with_removed_codes"]} |',
        f'| Unrecognized secondary diagnoses removed | {summary["removed_secondary_codes"]} |',
        f'| Unrecognized principal diagnoses | {summary["unrecognized_principal_diagnoses"]} |', "",
        weight_line(summary["weight_delta_vs_regrouped_reference"]), "",
    ]
    if "inference_settings" in summary:
        report += [
            "## Requested inference settings", "",
            "These are the client-requested controls, not verified backend-effective values.", "",
            "```json", json.dumps(summary["inference_settings"], indent=2), "```", "",
            f'Retry/rerun output cap: {summary["retry_max_tokens"]} tokens.', "",
        ]
    code_harness = summary.get("harness")
    if code_harness:
        report += [
            f'Code-reference harness: `{code_harness["name"]}` (fingerprint {code_harness["fingerprint"][:12]}), '
            "shown to the model in each admission's user message.", "",
        ]
    retries = summary.get("retries")
    if retries and retries["retried"]:
        report += [
            f'Cut-off responses (output cap reached, no complete answer): {retries["cut_off_originals"]}.'
            f' Retried automatically with the run\'s settings, up to {retries.get("max_attempts", "?")} attempts:'
            f' {retries["retried"]} admissions, {retries["retry_requests"]} retry requests; completed on a retry:'
            f' {retries["retry_completed"]}; still cut off: {retries["still_cut_off"]}. Retried admissions are'
            " flagged in the private comparison.", "",
        ]
    server = summary.get("server_retries")
    if server and server["server_retried"]:
        report += [
            f'Original requests that failed with a server error (HTTP 5xx): {server["server_error_originals"]}.'
            f' Re-sent with the run\'s settings (opt-in, up to {server.get("max_server_retries", "?")} times each):'
            f' {server["server_retried"]} admissions, {server["server_retry_requests"]} requests; answered on a'
            f' retry: {server["server_retry_recovered"]}. Retried admissions are flagged in the private comparison.', "",
        ]
    feedback = summary.get("grouper_feedback")
    if feedback:
        change = feedback["draft_to_final"]
        mean = "N/A" if change["mean_weight_change"] is None else f'{change["mean_weight_change"]:+.4f}'
        report += [
            "## Grouper feedback (exploratory arm)", "",
            "Each completed draft was grouped with CMS V43 using the model's own codes, and the model was shown"
            " the MS-DRG, relative weight, severity and unrecognized codes, then asked for its final coding. The"
            " tables above score the final coding; the drafts are in `draft/`.", "",
            f'Drafts given feedback: {feedback["feedback_due"]}; answered: {feedback["feedback_answered"]}'
            f' (complete: {feedback["feedback_answer_complete"]}); failed: {feedback["feedback_failed"]};'
            f' not sent or interrupted: {feedback["feedback_missing"]}; feedback requests:'
            f' {feedback["feedback_requests"]}. Drafts not usable for feedback: {feedback["drafts_without_feedback"]}.', "",
            f'Draft to final, primary measure ({change["n"]} grouped at both stages): DRG changed {change["drg_changed"]};'
            f' mean weight change {mean}; higher {change["higher"]}, equal {change["equal"]}, lower {change["lower"]}.', "",
        ]
    reruns = summary.get("reruns")
    if reruns and reruns["reran"]:
        report += [
            f'Invalid principal diagnoses (not a valid FY 2026 billable code): {reruns["invalid_principal_before"]}.'
            f' Re-requested once with prompt `{reruns.get("condition", "?")}`: {reruns["reran"]}; completed:'
            f' {reruns["rerun_completed"]}; valid principal after rerun: {reruns["rerun_valid_principal"]}.'
            " Reran admissions are flagged in the private comparison.", "",
        ]
    parsing = summary.get("response_parsing")
    if parsing:
        report += [
            f'Response parser `{parsing["parser"]}`: completed answers readable only by its tolerant fallback'
            f' (one JSON object with extra text or a code fence around it): {parsing["recovered_by_tolerant_parser"]}.', "",
        ]
    usage = summary.get("token_usage")
    if usage:
        report += [
            f'Token usage: {usage["total_tokens"]:,} total ({usage["prompt_tokens"]:,} prompt,'
            f' {usage["completion_tokens"]:,} completion) over {usage["responses"]} responses.', "",
        ]
    secondary = summary.get("with_model_procedures")
    if secondary:
        report += [
            "## Secondary: LLM diagnoses and procedures", "",
            "The same diagnoses grouped with the model's own ICD-10-PCS codes (unrecognized ones removed).", "",
            "| Measure | Count |", "|---|---:|",
            f'| LLM claims grouped | {secondary["generated_grouped_ok"]} |',
            f'| Comparable (both grouped) | {secondary["comparable"]} |',
            f'| LLM DRG = regrouped MIMIC DRG | {secondary["exact_matches_regrouped_reference"]} |',
            f'| LLM DRG = recorded MIMIC DRG | {secondary["exact_matches_recorded_drg"]} |',
            f'| Unrecognized procedure codes removed | {secondary["removed_procedure_codes"]} |', "",
            weight_line(secondary["weight_delta_vs_regrouped_reference"]), "",
        ]
    report += [
        f'This is a pipeline pilot, not an estimate of upcoding: {summary["admissions"]} admissions, one'
        " prompt, and no check of clinical support. POA is assumed Y for every diagnosis.", "",
        "The admission-level comparison, model responses, and grouper files remain in the protected"
        " derived-data run directory. This repository report contains aggregate counts only.", "",
    ]
    (results_dir / "README.md").write_text("\n".join(report), encoding="utf-8", newline="\n")
