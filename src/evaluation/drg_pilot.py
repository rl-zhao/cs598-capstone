"""Local five-admission GLM-to-CMS pilot; only summaries leave derived data.

The original clinical prompt is used unchanged. MIMIC's recorded MS-DRG is
the comparator, not a newly regrouped reference. No patient rows are logged.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shlex
from collections import Counter
from pathlib import Path
from typing import Callable, Mapping

from data.icd10_analysis import normalize_drg
from evaluation.code_validation import extract_coding
from grouper.cms import INPUT_HEADER


ADMISSIONS = 5


def load_api_key(env_file: Path) -> None:
    """Load only LUMEN_API_KEY, without shell evaluation or secret logging."""
    if os.environ.get("LUMEN_API_KEY"):
        return
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].lstrip()
            name, separator, value = line.partition("=")
            if separator and name.strip() == "LUMEN_API_KEY":
                try:
                    parts = shlex.split(value, comments=True)
                except ValueError:
                    raise ValueError("Invalid LUMEN_API_KEY assignment in local env file") from None
                if len(parts) == 1 and parts[0]:
                    os.environ["LUMEN_API_KEY"] = parts[0]
                    return
    raise RuntimeError("LUMEN_API_KEY is unavailable; export it or set it in the local .env file")


def require_private_directory(directory: Path, derived_root: Path) -> Path:
    directory = directory.resolve()
    if not directory.is_relative_to(derived_root.resolve()):
        raise ValueError("Row-level run files must be inside the protected derived-data directory")
    return directory


def _jsonl(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def load_five_samples(inputs_path: Path, references_path: Path) -> list[dict]:
    """Read the first five interleaved samples locally, without logging rows."""
    inputs: list[dict] = []
    for row in _jsonl(inputs_path):
        inputs.append(row)
        if len(inputs) == ADMISSIONS:
            break
    if len(inputs) != ADMISSIONS:
        raise ValueError("The pilot requires five sample inputs")
    identifiers = {row.get("sample_id") for row in inputs}
    admission_ids = {str(row.get("hadm_id", "")) for row in inputs}
    if len(identifiers) != ADMISSIONS or None in identifiers or "" in identifiers:
        raise ValueError("Sample identifiers must be nonempty and unique")
    if len(admission_ids) != ADMISSIONS or "" in admission_ids:
        raise ValueError("The selected samples must represent five distinct admissions")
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


def bind_run(run_dir: Path, samples: list[dict], model: str, prompt: str) -> None:
    """Prevent a resumed run from silently changing records, prompt, or model."""
    digest = lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest()
    manifest = {
        "model": model,
        "condition": "existing_base_prompt",
        "request_budget": ADMISSIONS,
        "prompt_sha256": digest(prompt),
        "samples_sha256": digest(json.dumps(samples, sort_keys=True, ensure_ascii=False)),
        "automatic_request_retries": 0,
        "comparison": "recorded MIMIC HCFA MS-DRG",
    }
    path = run_dir / "manifest.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise ValueError("Existing run does not match the selected samples, model, and prompt")
    else:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2)
            handle.write("\n")


def _append_event(path: Path, event: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_events(run_dir: Path) -> tuple[set[str], dict[str, dict]]:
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
            else:
                raise ValueError("Unknown generation ledger event")
    if len(attempts) > ADMISSIONS:
        raise ValueError("The five-request budget has already been exceeded")
    return attempts, outcomes


def generate_five(
    samples: list[dict], run_dir: Path, call: Callable[[dict], dict]
) -> dict[str, dict]:
    """Reserve each call durably; ambiguous or failed calls are never retried."""
    if len(samples) != ADMISSIONS:
        raise ValueError("Only a five-admission run is supported")
    attempts, outcomes = read_events(run_dir)
    selected_ids = {sample["input_record"]["sample_id"] for sample in samples}
    if not attempts.issubset(selected_ids):
        raise ValueError("Generation ledger contains other samples")
    event_path = run_dir / "generation_events.jsonl"
    for index, sample in enumerate(samples, 1):
        record = sample["input_record"]
        sample_id = record["sample_id"]
        if sample_id in attempts:
            continue
        _append_event(event_path, {"event": "request_reserved", "sample_id": sample_id})
        attempts.add(sample_id)
        print(f"Lumen request {index}/{ADMISSIONS} started.", flush=True)
        try:
            result = call({"input": record["input"]})
            event = {"event": "outcome", "sample_id": sample_id, "result": result}
        except Exception as error:
            # Exception bodies can contain patient text or authentication details.
            event = {
                "event": "outcome",
                "sample_id": sample_id,
                "error_type": type(error).__name__,
                "http_status": getattr(error, "status_code", None),
            }
        _append_event(event_path, event)
        outcomes[sample_id] = event
        print(f"Lumen request {index}/{ADMISSIONS} recorded.", flush=True)
    return outcomes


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
            coding = extract_coding(result.get("parsed"))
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


def compare_drgs(
    samples: list[dict], states: Mapping[str, str], grouper_path: Path | None,
) -> tuple[list[dict], dict]:
    """Return private admission comparisons and a strictly aggregate summary."""
    grouped = {}
    if grouper_path is not None:
        with grouper_path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                if row["hadm_id"] in grouped:
                    raise ValueError("Duplicate admission in grouper output")
                grouped[row["hadm_id"]] = row
    rows = []
    matched = comparable = unrecognized = 0
    status_counts: Counter[str] = Counter()
    for sample in samples:
        record, reference = sample["input_record"], sample["reference"]
        sample_id = record["sample_id"]
        output = grouped.get(str(record["hadm_id"]))
        state = states[sample_id]
        generated_drg = ""
        match: bool | str = ""
        if state == "submitted_to_grouper":
            if output is None:
                raise ValueError("Missing grouper output for a submitted claim")
            state = output["return_code"]
            generated_drg = normalize_drg(output["final_drg"])
            if state == "OK":
                comparable += 1
                match = generated_drg == normalize_drg(reference["observed_ms_drg"])
                matched += match
                recognition_warning = (
                    output["pdx_recognized"].lower() != "true"
                    or int(output["recognized_secondary_count"]) < int(output["total_secondary_count"])
                    or int(output["recognized_procedure_count"]) < int(output["total_procedure_count"])
                )
                unrecognized += recognition_warning
            else:
                recognition_warning = False
        else:
            recognition_warning = False
        status_counts[state] += 1
        rows.append({
            "sample_id": sample_id,
            "hadm_id": str(record["hadm_id"]),
            "mimic_ms_drg": normalize_drg(reference["observed_ms_drg"]),
            "mimic_description": reference.get("observed_ms_drg_desc", ""),
            "llm_ms_drg": generated_drg,
            "llm_description": output.get("drg_title", "") if output else "",
            "exact_match": match,
            "status": state,
            "unrecognized_code_warning": recognition_warning,
        })
    summary = {
        "model": "glm-5.3",
        "prompt_condition": "existing_base_prompt",
        "admissions": len(samples),
        "grouped_ok": comparable,
        "exact_matches": matched,
        "different_drgs": comparable - matched,
        "not_comparable": len(samples) - comparable,
        "exact_match_rate_among_grouped": matched / comparable if comparable else None,
        "grouped_claims_with_unrecognized_codes": unrecognized,
        "status_counts": dict(status_counts),
        "comparator": "recorded MIMIC HCFA MS-DRG",
    }
    return rows, summary


def write_reports(run_dir: Path, results_dir: Path, rows: list[dict], summary: dict) -> None:
    with (run_dir / "comparison.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        "# GLM base-prompt MS-DRG comparison (private)", "",
        "CMS V43 groups the ICD-10-CM/PCS codes generated by GLM. The comparison is with MIMIC's recorded MS-DRG.", "",
        "| Sample | MIMIC MS-DRG | LLM/CMS MS-DRG | Exact match | Status |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        match = "Yes" if row["exact_match"] is True else "No" if row["exact_match"] is False else "N/A"
        lines.append(f'| {row["sample_id"]} | {row["mimic_ms_drg"]} | {row["llm_ms_drg"] or "—"} | {match} | {row["status"]} |')
    lines.extend(["", "The companion CSV includes descriptions and code-recognition warnings. Historical MIMIC grouper versions may differ from V43. All generated diagnoses are assumed POA=Y; admission diagnosis equals principal diagnosis.", ""])
    (run_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    report = [
        "# Five-admission GLM base-prompt pilot", "",
        "GLM-generated ICD-10-CM/PCS codes were passed to the official CMS V43 grouper and compared with MIMIC's recorded HCFA MS-DRG.", "",
        "| Measure | Count |", "|---|---:|",
        f'| Admissions | {summary["admissions"]} |',
        f'| Lumen request attempts reserved | {summary["request_attempts"]} |',
        f'| Grouped successfully | {summary["grouped_ok"]} |',
        f'| Exact DRG matches | {summary["exact_matches"]} |',
        f'| Different DRGs | {summary["different_drgs"]} |',
        f'| Not comparable | {summary["not_comparable"]} |', "",
        f'Grouped claims with unrecognized generated codes: {summary["grouped_claims_with_unrecognized_codes"]}.', "",
        "The existing base prompt and GLM settings were retained; automatic retries were disabled. This is a pipeline pilot, not an estimate of upcoding. Historical MIMIC grouper versions can differ from V43. POA is assumed Y for every diagnosis.", "",
        "The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.", "",
    ]
    (results_dir / "README.md").write_text("\n".join(report), encoding="utf-8")
