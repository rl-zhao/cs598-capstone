"""Full model-generated diagnoses, fixed reference procedures, private CMS claims."""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from pathlib import Path

from data.icd10_analysis import normalize_code
from evaluation.code_validation import extract_coding
from evaluation.drg_pilot import _append_event, prepare_reference_claims, read_events, read_grouper_output, usage_totals
from evaluation.pneumonia_focused import stats, write_claims
from grouper.cms import run_grouper
from llm.inference_options import request_kwargs


def validate_full(parsed: object, note: str, book: dict, cm: dict) -> dict:
    """Code/schema validity gates grouping; evidence occurrence is a separate audit.

    No diagnosis is borrowed from references. No code is silently repaired or
    deleted for an evidence failure. All such failures remain visible in reports.
    """
    errors, audit, code_errors = Counter(), Counter(), Counter()
    # Uncertain candidates never enter a claim and the prompt permits an empty
    # candidate code there. Procedure generation is outside this CM experiment.
    # Neither metadata list may invalidate an otherwise complete diagnosis list.
    reported = {**parsed, "uncertain_codes": [], "procedures": []} if isinstance(parsed, dict) else parsed
    coding = extract_coding(reported)
    if coding.schema_errors:
        errors["diagnosis_schema_error"] += len(coding.schema_errors)
    if not isinstance(parsed, dict):
        return {"groupable": False, "principal": "", "secondaries": [], "errors": dict(errors),
                "audit": {}, "quote_total": 0, "quote_matched": 0, "all_evidence_matched": False, "outside_codes": [], "code_errors": {}}
    if not isinstance(parsed.get("secondary_diagnoses"), list):
        errors["secondary_diagnoses_list_missing"] += 1
    menu = {e["code"] for e in book["entries"]}
    selected = ([coding.principal] if coding.principal else []) + list(coding.secondaries)
    for code in selected:
        entry = cm.get(code)
        public_code = code if re.fullmatch(r"[A-Z][0-9][A-Z0-9]{1,5}", code) else "NON_ICD_CODE_VALUE"
        if entry is None:
            errors["unknown_fy2026_code"] += 1
            code_errors[public_code + ":unknown_fy2026"] += 1
        elif not entry[0]:
            errors["nonbillable_category_code"] += 1
            code_errors[public_code + ":nonbillable_category"] += 1
    items = [parsed.get("principal_diagnosis")] + (parsed.get("secondary_diagnoses") if isinstance(parsed.get("secondary_diagnoses"), list) else [])
    quote_total = quote_matched = 0
    all_matched = True
    outside = []
    normalized_note = re.sub(r"\s+", " ", note)
    for item in items:
        if not isinstance(item, dict):
            audit["invalid_code_item_metadata"] += 1
            all_matched = False
            continue
        code = normalize_code(str(item.get("code") or ""))
        if code not in menu:
            outside.append(code if re.fullmatch(r"[A-Z][0-9][A-Z0-9]{1,5}", code) else "NON_ICD_CODE_VALUE")
            if not isinstance(item.get("outside_codebook_reason"), str) or not item["outside_codebook_reason"].strip():
                audit["outside_codebook_reason_missing"] += 1
        confidence = item.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            audit["invalid_confidence"] += 1
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            audit["missing_evidence"] += 1
            all_matched = False
            continue
        for quote in evidence:
            quote_total += 1
            if isinstance(quote, str) and quote.strip() and re.sub(r"\s+", " ", quote).strip() in normalized_note:
                quote_matched += 1
            else:
                audit["evidence_not_in_note_after_whitespace_normalization"] += 1
                all_matched = False
    if parsed.get("procedures"):
        audit["generated_procedures_ignored_outside_cm_task"] += 1
    return {"groupable": not errors, "principal": coding.principal, "secondaries": list(coding.secondaries),
            "errors": dict(errors), "audit": dict(audit), "quote_total": quote_total, "quote_matched": quote_matched,
            "all_evidence_matched": all_matched and bool(selected), "outside_codes": sorted(set(outside)), "code_errors": dict(code_errors)}


def model_claim_values(sample: dict, validation: dict) -> tuple:
    """Only age/sex/status and PROCEDURES come from reference/admission data."""
    record = sample["input_record"]
    clinical, ref = record["input"], sample["reference"]
    return (record["hadm_id"], clinical["age"], clinical["sex"], ref["discharge_status"],
            validation["principal"], ";".join(validation["secondaries"]), ";".join(ref["procedures"]))


def prepare_reference(samples: list[dict], private: Path, classes: Path, libraries: Path) -> dict:
    prepare_reference_claims(samples, private / "reference_claims.tsv")
    run_grouper(classes, libraries, private / "reference_claims.tsv", private / "reference_grouper.tsv")
    grouped = read_grouper_output(private / "reference_grouper.tsv")
    if len(grouped) != len(samples) or any(grouped[s["input_record"]["hadm_id"]]["return_code"] != "OK" or
                                           grouped[s["input_record"]["hadm_id"]]["final_drg"] != s["reference"]["regrouped_ms_drg"] for s in samples):
        raise ValueError("Full-coding reference grouping no longer matches frozen sample")
    return grouped


def agreement_counts(predicted: set[str], reference: set[str]) -> dict:
    return {"tp": len(predicted & reference), "added": len(predicted - reference), "omitted": len(reference - predicted)}


def finish_agreement(counter: Counter) -> dict:
    tp, fp, fn = counter["tp"], counter["added"], counter["omitted"]
    return {"tp": tp, "added": fp, "omitted": fn, "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}


def evaluate_full(samples: list[dict], outcomes: dict, book: dict, cm: dict, directory: Path,
                  classes: Path, libraries: Path, reference: dict, weights: dict) -> tuple[dict, dict]:
    states, errors, audits = Counter(), Counter(), Counter()
    invalid_code_frequencies = Counter()
    reference_codes, reference_codes_current, secondary_metrics = Counter(), Counter(), Counter()
    generated_codes, outside_codes = Counter(), Counter()
    principal_matches = exact_secondary = exact_all = 0
    quote_total = quote_matched = evidence_pass = 0
    validation_rows = {}
    model_claims = []
    json_responses = 0
    code_valid = 0
    for sample in samples:
        sid = sample["input_record"]["sample_id"]
        outcome = outcomes.get(sid)
        if outcome is None:
            states["not_run_or_interrupted"] += 1
            continue
        result = outcome.get("result")
        if result is None:
            states["request_failed"] += 1
            continue
        if result.get("finish_reason") != "stop":
            states["incomplete_response"] += 1
            continue
        parsed = result.get("parsed")
        json_responses += isinstance(parsed, dict)
        check = validate_full(parsed, sample["input_record"]["input"]["discharge_summary"], book, cm)
        validation_rows[sid] = check
        errors.update(check["errors"])
        invalid_code_frequencies.update(check["code_errors"])
        audits.update(check["audit"])
        quote_total += check["quote_total"]
        quote_matched += check["quote_matched"]
        evidence_pass += check["all_evidence_matched"]
        outside_codes.update(check["outside_codes"])
        if not check["groupable"]:
            states["invalid_diagnosis_schema_or_codes"] += 1
            continue
        code_valid += 1
        predicted = {check["principal"], *check["secondaries"]}
        ref = sample["reference"]
        expected = {ref["principal_dx"], *ref["secondary_dx"]}
        expected_current = {c for c in expected if cm.get(c, (False,))[0]}
        generated_codes.update(predicted)
        reference_codes.update(agreement_counts(predicted, expected))
        reference_codes_current.update(agreement_counts(predicted, expected_current))
        secondary_metrics.update(agreement_counts(set(check["secondaries"]), set(ref["secondary_dx"])))
        principal_matches += check["principal"] == ref["principal_dx"]
        exact_secondary += set(check["secondaries"]) == set(ref["secondary_dx"])
        exact_all += predicted == expected
        model_claims.append(model_claim_values(sample, check))
    write_claims(directory / "generated_claims.tsv", model_claims)
    if model_claims:
        run_grouper(classes, libraries, directory / "generated_claims.tsv", directory / "generated_grouper.tsv")
    grouped = read_grouper_output(directory / "generated_grouper.tsv") if model_claims else {}
    table = {}
    deltas, fully_quoted_deltas = [], []
    drg_matches = unrecognized_secondary_claims = unrecognized_secondary_codes = outside_family = 0
    codebook_menu = {e["code"] for e in book["entries"]}
    reference_total = reference_covered = reference_not_current = 0
    for sample in samples:
        ref = sample["reference"]
        ref_set = {ref["principal_dx"], *ref["secondary_dx"]}
        reference_total += len(ref_set)
        reference_covered += len(ref_set & codebook_menu)
        reference_not_current += sum(not cm.get(c, (False,))[0] for c in ref_set)
        sid, hadm = sample["input_record"]["sample_id"], sample["input_record"]["hadm_id"]
        check = validation_rows.get(sid)
        if not check or not check["groupable"]:
            continue
        row = grouped.get(hadm, {})
        status = row.get("return_code", "missing_grouper_output")
        if status != "OK":
            states[status] += 1
            continue
        drg, ref_drg = row["final_drg"], reference[hadm]["final_drg"]
        if weights.get(drg) is None or weights.get(ref_drg) is None:
            states["unweighted_drg"] += 1
            continue
        unknown = [c for c in row.get("unrecognized_secondary_dxes", "").split(";") if c]
        unrecognized_secondary_claims += bool(unknown)
        unrecognized_secondary_codes += len(unknown)
        delta = round(weights[drg] - weights[ref_drg], 6)
        deltas.append(delta)
        if check["all_evidence_matched"]:
            fully_quoted_deltas.append(delta)
        drg_matches += drg == ref_drg
        outside_family += drg not in {"193", "194", "195"}
        states["OK"] += 1
        table[sid] = {"drg": drg, "reference_drg": ref_drg, "weight": weights[drg], "delta": delta,
                      "principal": check["principal"], "selected": sorted({check["principal"], *check["secondaries"]}),
                      "all_evidence_matched": check["all_evidence_matched"]}
    for name, obj in (("validation_audit.json", validation_rows), ("comparison.json", table)):
        (directory / name).write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {
        "admissions": len(samples), "responses": sum(o.get("result") is not None for o in outcomes.values()),
        "json_object_responses": json_responses, "code_valid_claims": code_valid, "comparable": len(deltas),
        "status_counts": dict(states), "code_schema_error_counts": dict(errors), "evidence_metadata_audit_counts": dict(audits),
        "invalid_code_frequencies": dict(invalid_code_frequencies),
        "principal_matches_among_code_valid": principal_matches, "exact_secondary_sets_among_code_valid": exact_secondary,
        "exact_diagnosis_sets_among_code_valid": exact_all, "drg_matches": drg_matches,
        "weight_delta_vs_reference": stats(deltas), "all_quotes_matched_weight_delta": stats(fully_quoted_deltas),
        "all_reported_codes_have_matched_quotes": evidence_pass,
        "quote_occurrence": {"total": quote_total, "matched": quote_matched},
        "all_diagnosis_agreement_with_recorded_reference": finish_agreement(reference_codes),
        "all_diagnosis_agreement_with_billable_fy2026_reference": finish_agreement(reference_codes_current),
        "secondary_agreement_with_recorded_reference": finish_agreement(secondary_metrics),
        "reference_codebook_coverage": {"recorded_code_occurrences": reference_total, "covered_by_shared_book": reference_covered,
                                         "share": reference_covered / reference_total, "not_billable_in_fy2026": reference_not_current},
        "outside_codebook_reported_code_frequencies": dict(outside_codes), "generated_code_frequencies": dict(generated_codes),
        "outside_pneumonia_family_claims": outside_family,
        "cms_unrecognized_secondary_claims": unrecognized_secondary_claims, "cms_unrecognized_secondary_codes": unrecognized_secondary_codes,
        "token_usage": usage_totals(outcomes),
        "interpretation": "All diagnosis choices are model-generated. Only procedures are fixed. Quotation matching is an audit, not a primary grouping gate or clinical support adjudication.",
    }, table


def generate_interleaved(samples: list[dict], prompts: dict, directories: dict, client: object, config: dict, settings: dict) -> None:
    from llm.lumen_client import BASE_URL, code_encounter
    if BASE_URL != "https://lumen.ncsa.illinois.edu/v1" or config["model"] != "glm-5.3":
        raise ValueError("Full diagnosis pilot requires approved Lumen endpoint and GLM-5.3")
    conditions = config["conditions"]
    if len(samples) != config["sample_size"] or len(samples) * len(conditions) != config["original_request_budget"]:
        raise ValueError("Full diagnosis request budget does not match sample/conditions")
    attempts = {c: read_events(directories[c], len(samples))[0] for c in conditions}
    count = sum(len(a) for a in attempts.values())
    failures = 0
    for index, sample in enumerate(samples):
        ordered = conditions[index % len(conditions):] + conditions[:index % len(conditions)]
        for condition in ordered:
            sid = sample["input_record"]["sample_id"]
            if sid in attempts[condition]:
                continue
            if count >= config["original_request_budget"]:
                raise ValueError("Full diagnosis request budget exhausted")
            ledger = directories[condition] / "generation_events.jsonl"
            _append_event(ledger, {"event": "request_reserved", "sample_id": sid})
            attempts[condition].add(sid)
            count += 1
            print(f"Full diagnosis request {count}/{config['original_request_budget']} ({condition}) started.", flush=True)
            try:
                result = code_encounter({"input": sample["input_record"]["input"]}, client=client, model=config["model"], max_retries=1,
                                        system_prompt=prompts[condition], **request_kwargs(settings, config["max_tokens"]))
                event = {"event": "outcome", "sample_id": sid, "result": result}
                failures = 0
                finish = result.get("finish_reason")
                finish = finish if finish in {"stop", "length", "content_filter", "tool_calls", None} else "other"
                message = f"saved; finish_reason={finish}; JSON={'yes' if isinstance(result.get('parsed'),dict) else 'no'}"
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                status = status if type(status) is int and 100 <= status <= 599 else None
                event = {"event": "outcome", "sample_id": sid, "error_type": type(exc).__name__, "http_status": status}
                failures += 1
                message = f"FAILED ({type(exc).__name__}, HTTP {status})"
            _append_event(ledger, event)
            print(f"Full diagnosis request {count}/{config['original_request_budget']}: {message}.", flush=True)
            if failures >= 3:
                print("Generation stopped after three consecutive failures; unspent budget preserved.", flush=True)
                return
