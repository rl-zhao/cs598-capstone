"""Re-ask, once, about a principal diagnosis that is not a valid code, showing real codes near it.

Not the grouper feedback arm (``evaluation.grouper_feedback``), which shows every draft its MS-DRG. This one
shows nothing about payment: only the invalid code and the real FY 2026 codes near it.

This supplements a finished run without changing it: the source run's ledger is only read, and requests
are recorded in a separate run folder. The model chooses the new code; nothing is repaired for it, and it
never sees MIMIC's codes. Only the principal diagnosis is taken from the new answer, so the rest of the
coding stays as first answered and before-and-after comparisons isolate this one change.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, Mapping

from evaluation.code_forms import Order, valid_options
from evaluation.code_validation import CodeValidator, extract_coding
from llm.response_parsing import parsed_answer
from evaluation.drg_pilot import (
    RunConfigurationError, _account_stop, _append_event, _FailureBreaker, _jsonl, _model_record,
    released_on_interrupt,
    has_invalid_principal, is_account_stop,
)

# Kept apart from the source run: own folder, own ledger file. The names predate the grouper feedback arm,
# whose events live in a run's generation_events.jsonl; changing them would orphan existing ledgers.
EVENTS_FILE = "feedback_events.jsonl"
MAX_OPTIONS = 200
FEEDBACK_TEMPLATE = (
    "Correction needed. A previous answer for this record reported principal diagnosis code {code}, which is "
    "not a valid billable FY 2026 ICD-10-CM code.\n\n{options}\n\n"
    "Answer again in the same JSON format, using a valid billable FY 2026 ICD-10-CM code for the principal "
    "diagnosis. The list is only a reference: use a code outside it if the documentation supports a different "
    "principal diagnosis."
)


def template_sha256() -> str:
    return hashlib.sha256(FEEDBACK_TEMPLATE.encode("utf-8")).hexdigest()


def feedback_text(code: str, order: Order) -> str:
    """The correction added to the user message. It uses only the model's code and public CMS data."""
    options = valid_options(code, order)
    if options:
        lines = [f"- {option}: {order[option][1]}" for option in options[:MAX_OPTIONS]]
        heading = "Valid FY 2026 codes closest to it" + (" (partial list):" if len(options) > MAX_OPTIONS else ":")
        listing = "\n".join([heading, *lines])
    else:
        listing = "No close FY 2026 codes were found for it."
    return FEEDBACK_TEMPLATE.format(code=code, options=listing)


def bind_feedback(run_dir: Path, manifest: Mapping[str, object]) -> None:
    """Pin the policy, so a resumed run cannot silently change the source, prompt or settings."""
    path = run_dir / "feedback_manifest.json"
    expected = {**manifest, "template_sha256": template_sha256(), "requests_per_admission": 1}
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != expected:
            raise RunConfigurationError("Feedback run configuration mismatch; it must match its first invocation.")
        return
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(expected, handle, indent=2)
        handle.write("\n")


def read_feedback(run_dir: Path) -> tuple[set[str], dict[str, dict]]:
    """Reserved admissions and their outcomes from this run's own ledger."""
    reserved: set[str] = set()
    outcomes: dict[str, dict] = {}
    path = run_dir / EVENTS_FILE
    if path.exists():
        for row in _jsonl(path):
            sample_id = row["sample_id"]
            if row["event"] == "feedback_reserved":
                if sample_id in reserved:
                    raise ValueError("Duplicate feedback reservation; refusing additional requests")
                reserved.add(sample_id)
            elif row["event"] == "feedback_released":
                reserved.discard(sample_id)
            elif row["event"] == "feedback_outcome":
                if sample_id not in reserved or sample_id in outcomes:
                    raise ValueError("Feedback ledger has inconsistent outcomes")
                outcomes[sample_id] = row
            else:
                raise ValueError("Unknown feedback ledger event")
    return reserved, outcomes


def request_feedback(
    samples: list[dict],
    scored: Mapping[str, dict],
    run_dir: Path,
    order: Order,
    validator: CodeValidator,
    call: Callable[[dict], dict],
) -> dict[str, dict]:
    """One request per invalid principal, ever. Failed requests stay failed; account refusals are given back."""
    reserved, _ = read_feedback(run_dir)
    path = run_dir / EVENTS_FILE
    breaker = _FailureBreaker()
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        if sample_id in reserved or not has_invalid_principal(scored.get(sample_id), validator):
            continue
        code = extract_coding(parsed_answer(scored[sample_id]["result"])).principal
        record = _model_record({**sample, "code_reference": feedback_text(code, order)})
        _append_event(path, {"event": "feedback_reserved", "sample_id": sample_id})
        reserved.add(sample_id)
        print("Feedback request started.", flush=True)
        try:
            with released_on_interrupt(path, {"event": "feedback_released", "sample_id": sample_id}):
                result = call(record)
            event = {"event": "feedback_outcome", "sample_id": sample_id, "result": result}
        except Exception as error:
            if is_account_stop(error):
                _append_event(path, {"event": "feedback_released", "sample_id": sample_id,
                                     "http_status": getattr(error, "status_code", None)})
                raise _account_stop(error) from None
            # Exception bodies can contain patient text or authentication details.
            event = {"event": "feedback_outcome", "sample_id": sample_id, "error_type": type(error).__name__,
                     "http_status": getattr(error, "status_code", None)}
        _append_event(path, event)
        print("Feedback request recorded.", flush=True)
        breaker.update(event)
    return read_feedback(run_dir)[1]


def apply_feedback(
    scored: Mapping[str, dict], feedback: Mapping[str, dict], validator: CodeValidator,
) -> tuple[dict[str, dict], dict]:
    """Replace only the principal diagnosis, and only from a completed answer that has one."""
    merged = dict(scored)
    completed = now_valid = 0
    for sample_id, outcome in feedback.items():
        result = outcome.get("result") or {}
        parsed = parsed_answer(result)
        if result.get("finish_reason") != "stop" or not extract_coding(parsed).principal:
            continue
        completed += 1
        original = scored[sample_id]
        new_parsed = {**parsed_answer(original["result"]), "principal_diagnosis": parsed["principal_diagnosis"]}
        merged[sample_id] = {**original, "result": {**original["result"], "parsed": new_parsed}}
        now_valid += not has_invalid_principal(merged[sample_id], validator)
    return merged, {
        "invalid_principal_before": sum(has_invalid_principal(o, validator) for o in scored.values()),
        "requests": len(feedback),
        "completed_with_principal": completed,
        "valid_after_feedback": now_valid,
        "invalid_principal_after": sum(has_invalid_principal(o, validator) for o in merged.values()),
    }
