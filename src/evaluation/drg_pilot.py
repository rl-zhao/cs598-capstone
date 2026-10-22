"""Local five-admission GLM-to-CMS pilot; only summaries leave derived data.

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
from collections import Counter
from pathlib import Path
from typing import Callable, Mapping

from data.icd10_analysis import normalize_code, normalize_drg
from evaluation.code_validation import extract_coding
from grouper.cms import INPUT_HEADER


ADMISSIONS = 5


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
        "model": "glm-5.3",
        "prompt_condition": "existing_base_prompt",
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
) -> None:
    """Private admission-level files in ``run_dir``; aggregate-only files in ``results_dir``.

    ``rows``/``summary`` are the primary measure (MIMIC's procedures); the optional
    ``model_procedure_rows`` and ``summary["with_model_procedures"]`` are the secondary one.
    """
    for name, table in (("comparison.csv", rows), ("comparison_model_procedures.csv", model_procedure_rows)):
        if table:
            with (run_dir / name).open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(table[0]))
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
    (run_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")

    def weight_line(delta: Mapping[str, object]) -> str:
        mean = "n/a" if delta["mean"] is None else f'{delta["mean"]:+.4f}'
        return (
            f'Relative-weight delta, LLM minus regrouped MIMIC ({delta["n"]} comparable): mean {mean};'
            f' higher {delta["higher"]}, equal {delta["equal"]}, lower {delta["lower"]}.'
        )

    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    report = [
        "# Five-admission GLM base-prompt pilot", "",
        "GLM-generated ICD-10-CM codes were grouped with the official CMS V43 grouper, after removing"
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
        "This is a pipeline pilot, not an estimate of upcoding: five admissions, one prompt, and no"
        " check of clinical support. POA is assumed Y for every diagnosis.", "",
        "The admission-level comparison, model responses, and grouper files remain in the protected"
        " derived-data run directory. This repository report contains aggregate counts only.", "",
    ]
    (results_dir / "README.md").write_text("\n".join(report), encoding="utf-8")
