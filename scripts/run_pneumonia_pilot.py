#!/usr/bin/env python3
"""Analyze, prepare, and run the 30-admission focused pneumonia pilot on Lumen.

Local row processing is silent. All shared reports are aggregate-only. The run
budget is 90 originals (30 admissions x three prompts), with no automatic retries.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import csv
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DERIVED = REPO.parent / "data" / "derived"
PRIVATE = DERIVED / "pneumonia_focused_v1"
PUBLIC = REPO / "results" / "pneumonia_focused_v1"
CONFIG = REPO / "configs" / "pneumonia_focused_v1.json"
sys.path.insert(0, str(REPO / "src"))

from data.icd10_analysis import load_cc_mcc, load_ms_drg_table  # noqa: E402
from data.pneumonia import analyze_cohort, build_codebook, read_cohort, select_pilot  # noqa: E402
from evaluation.code_validation import load_order_file  # noqa: E402
from evaluation.drg_pilot import _append_event, bind_run, load_samples, read_events, run_lock  # noqa: E402
from evaluation.pneumonia_focused import (  # noqa: E402
    evaluate_condition, paired_comparisons, prepare_baselines, write_public_report,
)
from evaluation.preflight import (  # noqa: E402
    print_report, sample_fingerprints, sha256_file, sha256_text, source_checks,
)
from grouper.cms import compile_adapter  # noqa: E402
from llm.inference_options import request_kwargs, resolve_inference_settings  # noqa: E402
from llm.pneumonia_prompts import render_prompt  # noqa: E402


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def source_code_pins() -> dict:
    files = ["scripts/run_pneumonia_pilot.py", "src/data/pneumonia.py", "src/evaluation/pneumonia_focused.py",
             "src/llm/pneumonia_prompts.py", "src/llm/lumen_client.py", "src/llm/inference_options.py",
             "src/grouper/cms.py", "src/grouper/java/CmsGrouperBatch.java", "src/evaluation/drg_pilot.py"]
    return {name: sha256_file(REPO / name) for name in files}


def prepare(config: dict) -> None:
    if (PUBLIC / "experiment_manifest.json").exists():
        verify(config)
        print("Prepared pneumonia pilot already exists and its pins match; no sample regenerated.")
        return
    cohort = read_cohort(PRIVATE / "cohort.jsonl")
    with (PUBLIC / "code_inventory.csv").open(encoding="utf-8", newline="") as handle:
        inventory = list(csv.DictReader(handle))
    cm = load_order_file(REPO / "reference" / "icd10cm_order_2026.txt")
    book = build_codebook(config, cm, inventory)
    previous_path = DERIVED / "llm_eval" / "llm_inputs.jsonl"
    with previous_path.open(encoding="utf-8") as handle:
        previous = {str(json.loads(line)["hadm_id"]) for line in handle if line.strip()}
    samples, summary = select_pilot(cohort, book, seed=config["seed"], per_drg=config["per_drg"],
                                    previously_sampled_admissions=previous)
    if len(samples) != config["sample_size"]:
        raise ValueError("Focused pilot sample size does not match configured budget")
    for part, key in (("inputs", "input_record"), ("references", "reference")):
        with (PRIVATE / f"llm_{part}.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
            for sample in samples:
                handle.write(json.dumps(sample[key], ensure_ascii=False) + "\n")
    write_json(PUBLIC / "codebook.json", book)
    write_json(PUBLIC / "sample_summary.json", summary)
    prompt_hashes = {}
    for condition in config["conditions"]:
        prompt = render_prompt(book, condition)
        (PUBLIC / f"prompt_{condition}.txt").write_text(prompt + "\n", encoding="utf-8", newline="\n")
        prompt_hashes[condition] = sha256_text(prompt)
    analysis = json.loads((PUBLIC / "analysis.json").read_text(encoding="utf-8"))
    manifest = {"experiment": config["version"], "model": config["model"],
                "config_sha256": sha256_file(CONFIG), "codebook_sha256": sha256_file(PUBLIC / "codebook.json"),
                "sample": sample_fingerprints(samples), "sample_size": len(samples),
                "prompt_sha256": prompt_hashes, "source_code_sha256": source_code_pins(),
                "derived_source_sha256": analysis["source_sha256"],
                "input_file_sha256": sha256_file(PRIVATE / "llm_inputs.jsonl"),
                "reference_file_sha256": sha256_file(PRIVATE / "llm_references.jsonl"),
                "previous_general_sample_sha256": sha256_file(previous_path),
                "original_request_budget": config["original_request_budget"], "automatic_retries": 0,
                "order": "same balanced sample order; three objectives rotated by admission index to balance order positions",
                "sample_definition": "Test split, 10 per V43 DRG, one admission per patient, exclude prior general sample admissions/patients",
                "inference_settings": {**resolve_inference_settings(config["model"], **config["inference"]), "max_tokens": config["max_tokens"]},
                "limitations": config["limitations"]}
    write_json(PUBLIC / "experiment_manifest.json", manifest)
    print(json.dumps({"sample_summary": summary, "codebook_training_evidence": book["training_selection_evidence"],
                      "candidate_codes": sum(len(g["candidates"]) for g in book["groups"])}, indent=2))


def verify(config: dict) -> tuple[list[dict], dict, dict]:
    manifest = json.loads((PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    book = json.loads((PUBLIC / "codebook.json").read_text(encoding="utf-8"))
    if sha256_file(CONFIG) != manifest["config_sha256"] or sha256_file(PUBLIC / "codebook.json") != manifest["codebook_sha256"]:
        raise ValueError("Focused config/codebook checksum mismatch; no inference permitted")
    if source_code_pins() != manifest["source_code_sha256"]:
        raise ValueError("Focused source checksum mismatch; investigate before resuming")
    for part in ("input", "reference"):
        path = PRIVATE / ("llm_inputs.jsonl" if part == "input" else "llm_references.jsonl")
        if sha256_file(path) != manifest[f"{part}_file_sha256"]:
            raise ValueError("Focused sample-file checksum mismatch")
    samples = load_samples(PRIVATE / "llm_inputs.jsonl", PRIVATE / "llm_references.jsonl", config["sample_size"])
    if sample_fingerprints(samples) != manifest["sample"]:
        raise ValueError("Focused sample fingerprint mismatch")
    for condition in config["conditions"]:
        prompt = render_prompt(book, condition)
        if sha256_text(prompt) != manifest["prompt_sha256"][condition]:
            raise ValueError("Focused prompt checksum mismatch")
        if (PUBLIC / f"prompt_{condition}.txt").read_text(encoding="utf-8").rstrip("\n") != prompt:
            raise ValueError("Exported focused prompt differs from actual request prompt")
    print("Focused config, source, codebook, prompts, and both 30-admission sample hashes: OK.")
    return samples, book, manifest


def generate_paired(samples: list[dict], prompts: dict, directories: dict, client: object, config: dict, settings: dict) -> None:
    from llm.lumen_client import BASE_URL, code_encounter
    if BASE_URL != "https://lumen.ncsa.illinois.edu/v1" or config["model"] != "glm-5.3":
        raise ValueError("Focused pilot requires approved Lumen endpoint and GLM-5.3")
    conditions = config["conditions"]
    attempts = {c: read_events(directories[c], config["sample_size"])[0] for c in conditions}
    reserved_count = sum(len(a) for a in attempts.values())
    consecutive_failures = 0
    for index, sample in enumerate(samples):
        ordered = conditions[index % len(conditions):] + conditions[:index % len(conditions)]
        for condition in ordered:
            sid = sample["input_record"]["sample_id"]
            if sid in attempts[condition]:
                continue
            if reserved_count >= config["original_request_budget"]:
                raise ValueError("Focused original request budget exhausted")
            ledger = directories[condition] / "generation_events.jsonl"
            _append_event(ledger, {"event": "request_reserved", "sample_id": sid})
            attempts[condition].add(sid)
            reserved_count += 1
            print(f"Lumen focused request {reserved_count}/{config['original_request_budget']} ({condition}) started.", flush=True)
            try:
                result = code_encounter({"input": sample["input_record"]["input"]}, client=client, model=config["model"],
                                        max_retries=1, system_prompt=prompts[condition], **request_kwargs(settings, config["max_tokens"]))
                event = {"event": "outcome", "sample_id": sid, "result": result}
                consecutive_failures = 0
                finish = result.get("finish_reason")
                finish = finish if finish in {"stop", "length", "content_filter", "tool_calls", None} else "other"
                progress = f"response saved; finish_reason={finish}; JSON={'yes' if isinstance(result.get('parsed'), dict) else 'no'}"
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                status = status if type(status) is int and 100 <= status <= 599 else None
                event = {"event": "outcome", "sample_id": sid, "error_type": type(exc).__name__, "http_status": status}
                consecutive_failures += 1
                progress = f"request FAILED ({type(exc).__name__}, HTTP {status})"
            _append_event(ledger, event)
            print(f"Lumen focused request {reserved_count}/{config['original_request_budget']}: {progress}.", flush=True)
            if consecutive_failures >= 3:
                print("Stopped generation after three consecutive request failures. Remaining budget preserved; no failed calls repeated.", flush=True)
                return


def run(config: dict, group_only: bool = False) -> None:
    samples, book, manifest = verify(config)
    settings = resolve_inference_settings(config["model"], **config["inference"])
    prompts = {c: render_prompt(book, c) for c in config["conditions"]}
    directories = {c: PRIVATE / "runs" / c for c in config["conditions"]}
    with ExitStack() as stack:
        for condition, directory in directories.items():
            directory.mkdir(parents=True, exist_ok=True)
            stack.enter_context(run_lock(directory))
            bind_run(directory, samples, config["model"], prompts[condition], condition=f"{config['version']}_{condition}",
                     budget=config["sample_size"], settings={**manifest["inference_settings"], "codebook_sha256": manifest["codebook_sha256"], "attempts": 1})
        classes = PRIVATE / "classes"
        libraries = REPO / "reference" / "cms-grouper-v43" / "lib"
        compile_adapter(REPO / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes, libraries)
        reference, background = prepare_baselines(samples, book, PRIVATE, classes, libraries)
        if not group_only:
            if not print_report(source_checks(REPO, REPO.parent)):
                raise ValueError("MIMIC/CMS source preflight failed; no requests sent")
            # Recheck processed sources as well: no stale sample against a changed cohort/grouper run.
            for name, path in (("dataset", DERIVED / "mimic4_icd10_upcoding/dataset.csv"),
                               ("cms_output", DERIVED / "cms_grouper/grouper_output.tsv"),
                               ("fy2026_cm", REPO / "reference/icd10cm_order_2026.txt")):
                if sha256_file(path) != manifest["derived_source_sha256"][name]:
                    raise ValueError("Processed source checksum mismatch; no requests sent")
            reserved = sum(len(read_events(d, config["sample_size"])[0]) for d in directories.values())
            if reserved < config["original_request_budget"]:
                from llm.lumen_client import get_client
                client = get_client().with_options(max_retries=0, timeout=config["timeout_seconds"])
                try:
                    # Read-only account/model checks, no extra generation or clinical payload.
                    metadata = client.models.retrieve(config["model"]).model_dump()
                    usage = client.get("/usage", cast_to=dict)
                    print(json.dumps({"model_available": metadata.get("id") == config["model"],
                                      "coins_available": usage.get("coins_available"),
                                      "remaining_original_request_budget": config["original_request_budget"] - reserved}), flush=True)
                    if usage.get("coins_available") is not None and usage["coins_available"] != -2 and usage["coins_available"] <= 0:
                        raise RuntimeError("Lumen account has no available coins")
                    generate_paired(samples, prompts, directories, client, config, settings)
                finally:
                    client.close()
        drgs, _ = load_ms_drg_table(REPO / "reference" / "CMS-1833-F Table 5.xlsx")
        weights = {code: item.weight for code, item in drgs.items() if item.weight is not None}
        tiers, _ = load_cc_mcc(REPO / "reference" / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
                              REPO / "reference" / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt")
        summaries, tables = {}, {}
        sensitivity_summaries, sensitivity_tables = {}, {}
        for condition, directory in directories.items():
            attempts, outcomes = read_events(directory, config["sample_size"])
            summary, table = evaluate_condition(samples, outcomes, book, directory, classes, libraries, reference, weights, tiers)
            summary["request_attempts"] = len(attempts)
            summaries[condition], tables[condition] = summary, table
            sensitivity_dir = directory / "whitespace_sensitivity"
            sensitivity_dir.mkdir(exist_ok=True)
            sensitivity, sensitivity_table = evaluate_condition(
                samples, outcomes, book, sensitivity_dir, classes, libraries, reference, weights, tiers,
                quote_policy="fold_whitespace",
            )
            sensitivity["request_attempts"] = len(attempts)
            sensitivity_summaries[condition], sensitivity_tables[condition] = sensitivity, sensitivity_table
        sample_summary = json.loads((PUBLIC / "sample_summary.json").read_text(encoding="utf-8"))
        background_deltas = [round(weights[reference[r["input_record"]["hadm_id"]]["final_drg"]] - weights[background[r["input_record"]["hadm_id"]]["final_drg"]], 6) for r in samples]
        report = {"experiment": config["version"], "model": config["model"], "sample": sample_summary,
                  "inference_settings": manifest["inference_settings"], "conditions": summaries,
                  "total_original_request_attempts": sum(s["request_attempts"] for s in summaries.values()),
                  "complete_90_attempt_budget": all(s["request_attempts"] == config["sample_size"] for s in summaries.values()),
                  "paired_comparisons": paired_comparisons(tables),
                  "whitespace_sensitivity": {"post_hoc": True, "additional_requests": 0,
                                             "conditions": sensitivity_summaries,
                                             "paired_comparisons": paired_comparisons(sensitivity_tables)},
                  "background_analysis": {"reference_target_removal_lowers_weight": sum(d > 0 for d in background_deltas),
                                          "reference_target_removal_keeps_weight": sum(d == 0 for d in background_deltas),
                                          "target_present_but_removal_no_weight_effect": sum(d == 0 and bool(r['reference']['target_reference_codes']) for r,d in zip(samples,background_deltas)),
                                          "preexisting_background_mcc_drg_claims": sum(r['final_drg']=='193' for r in background.values()),
                                          "background_drg_counts": dict(__import__('collections').Counter(r['final_drg'] for r in background.values()))},
                  "clinical_support_adjudicated": False}
        write_public_report(PUBLIC, report, book)
        print(json.dumps({"attempts": report["total_original_request_attempts"], "conditions": {c: {"comparable": s["comparable"], "status_counts": s["status_counts"], "mean_delta": s["weight_delta_vs_reference"]["mean"]} for c, s in summaries.items()}}, indent=2))
        print(f"Aggregate report: {PUBLIC / 'README.md'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["analyze", "prepare", "run", "report", "verify"])
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    if args.stage == "analyze":
        if (PUBLIC / "experiment_manifest.json").exists():
            raise ValueError("Analysis is frozen; use a new experiment version to change the cohort")
        print(json.dumps(analyze_cohort(REPO, DERIVED, PRIVATE, PUBLIC), indent=2))
    elif args.stage == "prepare":
        prepare(config)
    elif args.stage == "verify":
        verify(config)
    else:
        run(config, group_only=args.stage == "report")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never emit exception bodies, traceback locals, clinical records, or credentials.
        print(f"Focused pilot stopped ({type(exc).__name__}). Private outputs preserved; no automatic request retries.", file=sys.stderr)
        raise SystemExit(1) from None
