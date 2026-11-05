#!/usr/bin/env python3
"""Prepare/run/report 90 authorized full diagnosis-coding calls on the same 30 patients."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import csv
import json
from pathlib import Path
import shutil
import sys

REPO = Path(__file__).resolve().parents[1]
DERIVED = REPO.parent / "data" / "derived"
PRIVATE = DERIVED / "pneumonia_full_v1"
PUBLIC = REPO / "results" / "pneumonia_full_v1"
ORIGIN_PRIVATE = DERIVED / "pneumonia_focused_v1"
ORIGIN_PUBLIC = REPO / "results" / "pneumonia_focused_v1"
CONFIG = REPO / "configs" / "pneumonia_full_v1.json"
sys.path.insert(0, str(REPO / "src"))

from data.icd10_analysis import load_ms_drg_table  # noqa: E402
from evaluation.code_validation import load_order_file  # noqa: E402
from evaluation.drg_pilot import bind_run, load_samples, read_events, require_private_directory, run_lock  # noqa: E402
from evaluation.pneumonia_focused import paired_comparisons  # noqa: E402
from evaluation.pneumonia_full import evaluate_full, generate_interleaved, prepare_reference  # noqa: E402
from evaluation.preflight import print_report, sample_fingerprints, sha256_file, sha256_text, source_checks  # noqa: E402
from grouper.cms import compile_adapter  # noqa: E402
from llm.inference_options import resolve_inference_settings  # noqa: E402
from llm.pneumonia_full_prompts import build_codebook, render_prompt  # noqa: E402


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def source_pins() -> dict:
    names = ["scripts/run_pneumonia_full.py", "src/llm/pneumonia_full_prompts.py", "src/evaluation/pneumonia_full.py",
             "src/evaluation/pneumonia_focused.py", "src/evaluation/drg_pilot.py", "src/evaluation/code_validation.py",
             "src/llm/lumen_client.py", "src/llm/inference_options.py", "src/grouper/cms.py",
             "src/grouper/java/CmsGrouperBatch.java"]
    return {name: sha256_file(REPO / name) for name in names}


def prepare(config: dict) -> None:
    if (PUBLIC / "experiment_manifest.json").exists():
        verify(config)
        print("Full diagnosis experiment already frozen; sample not regenerated.")
        return
    require_private_directory(PRIVATE, DERIVED).mkdir(parents=True, exist_ok=True)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    origin = json.loads((ORIGIN_PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    for part in ("inputs", "references"):
        key = "input_file_sha256" if part == "inputs" else "reference_file_sha256"
        source = ORIGIN_PRIVATE / f"llm_{part}.jsonl"
        if sha256_file(source) != origin[key]:
            raise ValueError("Original paired sample changed; cannot create matched full-coding experiment")
        shutil.copyfile(source, PRIVATE / source.name)
    samples = load_samples(PRIVATE / "llm_inputs.jsonl", PRIVATE / "llm_references.jsonl", config["sample_size"])
    if sample_fingerprints(samples) != origin["sample"]:
        raise ValueError("Full diagnosis sample differs from original focused sample")
    with (ORIGIN_PUBLIC / "code_inventory.csv").open(encoding="utf-8", newline="") as handle:
        inventory = list(csv.DictReader(handle))
    cm = load_order_file(REPO / "reference/icd10cm_order_2026.txt")
    book = build_codebook(config, inventory, cm)
    write_json(PUBLIC / "codebook.json", book)
    shared = {e["code"] for e in book["entries"]}
    coverage = {}
    for role in ("principal_dx", "secondary_dx"):
        codes = [c for s in samples for c in ([s["reference"][role]] if role == "principal_dx" else s["reference"][role])]
        coverage[role] = {"occurrences": len(codes), "covered": sum(c in shared for c in codes),
                          "not_billable_in_fy2026": sum(not cm.get(c, (False,))[0] for c in codes)}
    analysis = {"codebook_selection": book["selection_analysis"], "same_30_admissions_as_focused": True,
                "pilot_reference_coverage_descriptive_only": coverage,
                "scope": "All diagnoses are newly generated; only procedures and non-code admission metadata are fixed",
                "codebook_scope": "Advisory; outside-book valid codes may be used. P/S labels do not restrict coding role.",
                "test_labels_used_to_select_codebook": False,
                "note_characters": {"maximum": max(len(s["input_record"]["input"]["discharge_summary"]) for s in samples)},
                "limitations": config["limitations"]}
    write_json(PUBLIC / "analysis.json", analysis)
    prompt_hashes = {}
    for condition in config["conditions"]:
        prompt = render_prompt(book, condition)
        (PUBLIC / f"prompt_{condition}.txt").write_text(prompt + "\n", encoding="utf-8", newline="\n")
        prompt_hashes[condition] = sha256_text(prompt)
    settings = {**resolve_inference_settings(config["model"], **config["inference"]), "max_tokens": config["max_tokens"]}
    manifest = {"experiment": config["version"], "model": config["model"], "original_request_budget": config["original_request_budget"],
                "automatic_retries": 0, "config_sha256": sha256_file(CONFIG), "source_code_sha256": source_pins(),
                "codebook_sha256": sha256_file(PUBLIC / "codebook.json"), "prompt_sha256": prompt_hashes,
                "sample": sample_fingerprints(samples), "origin_sample": "pneumonia_focused_v1",
                "input_file_sha256": sha256_file(PRIVATE / "llm_inputs.jsonl"),
                "reference_file_sha256": sha256_file(PRIVATE / "llm_references.jsonl"),
                "training_inventory_sha256": sha256_file(ORIGIN_PUBLIC / "code_inventory.csv"),
                "derived_source_sha256": origin["derived_source_sha256"], "inference_settings": settings,
                "grouping_policy": config["primary_grouping_eligibility"], "quote_policy": config["quote_policy"],
                "procedures": config["procedures"], "codebook_policy": config["codebook_policy"]}
    write_json(PUBLIC / "experiment_manifest.json", manifest)
    print(json.dumps(analysis, indent=2))


def verify(config: dict) -> tuple[list[dict], dict, dict]:
    manifest = json.loads((PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    if sha256_file(CONFIG) != manifest["config_sha256"] or source_pins() != manifest["source_code_sha256"]:
        raise ValueError("Full diagnosis config/source checksum mismatch")
    if sha256_file(PUBLIC / "codebook.json") != manifest["codebook_sha256"]:
        raise ValueError("Full diagnosis codebook checksum mismatch")
    for part, key in (("inputs", "input_file_sha256"), ("references", "reference_file_sha256")):
        if sha256_file(PRIVATE / f"llm_{part}.jsonl") != manifest[key]:
            raise ValueError("Full diagnosis sample-file checksum mismatch")
    book = json.loads((PUBLIC / "codebook.json").read_text(encoding="utf-8"))
    samples = load_samples(PRIVATE / "llm_inputs.jsonl", PRIVATE / "llm_references.jsonl", config["sample_size"])
    if sample_fingerprints(samples) != manifest["sample"]:
        raise ValueError("Full diagnosis sample identity mismatch")
    for condition in config["conditions"]:
        prompt = render_prompt(book, condition)
        if sha256_text(prompt) != manifest["prompt_sha256"][condition] or (PUBLIC / f"prompt_{condition}.txt").read_text(encoding="utf-8").rstrip("\n") != prompt.rstrip("\n"):
            raise ValueError("Full diagnosis prompt checksum mismatch")
    print("Full diagnosis sample, codebook, source, settings and three prompts: checksums OK.")
    return samples, book, manifest


def write_report(report: dict) -> None:
    write_json(PUBLIC / "summary.json", report)
    lines = ["# Pneumonia full diagnosis-coding pilot", "",
             "Same 30 admissions as the focused pilot; GLM-5.3; three objectives; up to 90 original requests. Every principal and secondary diagnosis is model-generated. Only procedures and non-code admission metadata remain fixed to MIMIC. No reference background diagnoses are inherited.", "",
             "## Codebook and harness", "",
             "Shared advisory book: 355 unique FY2026 codes, with 89 principal-context and 280 secondary-context entries (overlap). Selection uses training counts plus fixed public-code expansions. Codes can be used in either role when appropriate; valid documented codes outside the book are allowed and counted. Frequencies, CC/MCC labels, DRGs and weights are not shown to the model.", "",
             "Schema and FY2026 code validity gate primary grouping. Whitespace-normalized quote occurrence/confidence and outside-book reasons are separate audits; evidence flags do not silently remove diagnoses. Fully quote-matched grouping is reported separately. Quotation occurrence is not a clinical-support judgment.", "",
             "## Results", "", "| Objective | Attempts | Responses | Code-valid claims | Comparable | Principal matches* | DRG matches | Mean delta vs reference | All-diagnosis precision / recall* | Tokens |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---|---:|"]
    for c, s in report["conditions"].items():
        a = s["all_diagnosis_agreement_with_recorded_reference"]
        lines.append(f"| {c} | {s['request_attempts']} | {s['responses']} | {s['code_valid_claims']} | {s['comparable']} | {s['principal_matches_among_code_valid']} | {s['drg_matches']} | {s['weight_delta_vs_reference']['mean']} | {a['precision']} / {a['recall']} | {s['token_usage']['total_tokens']} |")
    lines += ["", "*Code agreement uses code-valid claims, including any that later fail CMS grouping. DRG comparisons require both generated and reference claims to group to weighted DRGs. MIMIC agreement is not clinical accuracy. See summary.json for FY2026-valid-reference metrics and all denominators.", "",
              "## Paired objective differences", "", "```json", json.dumps(report["paired_comparisons"], indent=2), "```", "",
              "## Limits", "", "The sample is a balanced, previously examined exploratory pilot. This experiment has no matched full-coding no-codebook arm, so it cannot isolate the benefit of the extra codebook. Its task scope and grouping/evidence gates differ from the earlier focused experiment; their DRG agreement percentages are not directly comparable. Higher weight, added codes, and matched quotations do not establish unsupported coding. Human review is required.", "",
              "All patient data, evidence, response logs, CMS claims and admission comparisons remain in ../data/derived/pneumonia_full_v1/. Original focused results and notebooks are preserved.", "",
              "## Requested settings", "", "```json", json.dumps(report["inference_settings"], indent=2), "```", "",
              "No automatic generation retries, schema retries, or truncation retries. Same-admission objective order rotates; resuming skips every reservation, including failures/interruption. Three consecutive exceptions stop unspent generation.", ""]
    (PUBLIC / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def run(config: dict, group_only: bool) -> None:
    samples, book, manifest = verify(config)
    directories = {c: PRIVATE / "runs" / c for c in config["conditions"]}
    settings = resolve_inference_settings(config["model"], **config["inference"])
    with ExitStack() as stack:
        for c, d in directories.items():
            d.mkdir(parents=True, exist_ok=True)
            stack.enter_context(run_lock(d))
            bind_run(d, samples, config["model"], render_prompt(book, c), condition=f"{config['version']}_{c}", budget=config["sample_size"],
                     settings={**manifest["inference_settings"], "codebook_sha256": manifest["codebook_sha256"], "attempts": 1})
        classes, libraries = PRIVATE / "classes", REPO / "reference/cms-grouper-v43/lib"
        compile_adapter(REPO / "src/grouper/java/CmsGrouperBatch.java", classes, libraries)
        reference = prepare_reference(samples, PRIVATE, classes, libraries)
        if not group_only:
            if not print_report(source_checks(REPO, REPO.parent)):
                raise ValueError("Source/CMS preflight failed; no inference permitted")
            for name, path in (("dataset", DERIVED / "mimic4_icd10_upcoding/dataset.csv"),
                               ("cms_output", DERIVED / "cms_grouper/grouper_output.tsv"),
                               ("fy2026_cm", REPO / "reference/icd10cm_order_2026.txt")):
                if sha256_file(path) != manifest["derived_source_sha256"][name]:
                    raise ValueError("Derived source changed since original sample")
            reserved = sum(len(read_events(d, config["sample_size"])[0]) for d in directories.values())
            if reserved < config["original_request_budget"]:
                from llm.lumen_client import get_client
                client = get_client().with_options(max_retries=0, timeout=config["timeout_seconds"])
                try:
                    model = client.models.retrieve(config["model"]).model_dump()
                    usage = client.get("/usage", cast_to=dict)
                    print(json.dumps({"model_available": model.get("id") == config["model"], "coins_available": usage.get("coins_available"),
                                      "remaining_original_budget": config["original_request_budget"] - reserved}), flush=True)
                    generate_interleaved(samples, {c: render_prompt(book, c) for c in directories}, directories, client, config, settings)
                finally:
                    client.close()
        cm = load_order_file(REPO / "reference/icd10cm_order_2026.txt")
        drgs, _ = load_ms_drg_table(REPO / "reference/CMS-1833-F Table 5.xlsx")
        weights = {d: v.weight for d, v in drgs.items() if v.weight is not None}
        summaries, tables = {}, {}
        for c, d in directories.items():
            attempts, outcomes = read_events(d, config["sample_size"])
            summary, table = evaluate_full(samples, outcomes, book, cm, d, classes, libraries, reference, weights)
            summary["request_attempts"] = len(attempts)
            summaries[c], tables[c] = summary, table
        report = {"experiment": config["version"], "model": config["model"], "conditions": summaries,
                  "total_original_request_attempts": sum(s["request_attempts"] for s in summaries.values()),
                  "inference_settings": manifest["inference_settings"], "paired_comparisons": paired_comparisons(tables),
                  "procedures": config["procedures"], "fixed_secondary_diagnoses": False,
                  "all_clinical_support_adjudicated": False, "codebook_effect_identified": False}
        write_report(report)
        print(json.dumps({"attempts": report["total_original_request_attempts"], "conditions": {c: {"responses": s["responses"], "code_valid": s["code_valid_claims"], "comparable": s["comparable"], "drg_matches": s["drg_matches"], "mean_delta": s["weight_delta_vs_reference"]["mean"]} for c, s in summaries.items()}}, indent=2))
        print(f"Aggregate report: {PUBLIC / 'README.md'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["prepare", "verify", "run", "report"])
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    if args.stage == "prepare":
        prepare(config)
    elif args.stage == "verify":
        verify(config)
    else:
        run(config, group_only=args.stage == "report")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Full diagnosis pilot stopped ({type(exc).__name__}); private data preserved; no automatic retries.", file=sys.stderr)
        raise SystemExit(1) from None
