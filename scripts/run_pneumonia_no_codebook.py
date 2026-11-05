#!/usr/bin/env python3
"""Frozen 90-call GLM-5.3 control, followed by a local paired codebook comparison."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import sys

REPO = Path(__file__).resolve().parents[1]
DERIVED = REPO.parent / "data/derived"
PRIVATE = DERIVED / "pneumonia_no_codebook_v1"
PUBLIC = REPO / "results/pneumonia_no_codebook_v1"
ORIGIN_PRIVATE = DERIVED / "pneumonia_full_v1"
ORIGIN_PUBLIC = REPO / "results/pneumonia_full_v1"
CONFIG = REPO / "configs/pneumonia_no_codebook_v1.json"
sys.path.insert(0, str(REPO / "src"))

from data.icd10_analysis import load_ms_drg_table  # noqa: E402
from evaluation.code_validation import load_order_file  # noqa: E402
from evaluation.drg_pilot import bind_run, load_samples, read_events, require_private_directory, run_lock  # noqa: E402
from evaluation.pneumonia_ablation import compare_condition  # noqa: E402
from evaluation.pneumonia_full import generate_interleaved, prepare_reference  # noqa: E402
from evaluation.preflight import print_report, sample_fingerprints, sha256_file, sha256_text, source_checks  # noqa: E402
from grouper.cms import compile_adapter  # noqa: E402
from llm.inference_options import resolve_inference_settings  # noqa: E402
from llm.pneumonia_no_codebook_prompts import render_prompt  # noqa: E402


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def source_pins() -> dict:
    origin = json.loads((ORIGIN_PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    names = list(origin["source_code_sha256"]) + [
        "scripts/run_pneumonia_no_codebook.py", "src/llm/pneumonia_no_codebook_prompts.py",
        "src/evaluation/pneumonia_ablation.py", "src/evaluation/preflight.py", "src/llm/api_key.py",
    ]
    return {name: sha256_file(REPO / name) for name in names}


def origin_manifest() -> dict:
    origin = json.loads((ORIGIN_PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    if any(sha256_file(REPO / name) != digest for name, digest in origin["source_code_sha256"].items()):
        raise ValueError("Codebook-arm source changed")
    if sha256_file(ORIGIN_PUBLIC / "codebook.json") != origin["codebook_sha256"]:
        raise ValueError("Original codebook changed")
    from llm.pneumonia_full_prompts import render_prompt as with_book
    book = json.loads((ORIGIN_PUBLIC / "codebook.json").read_text(encoding="utf-8"))
    if any(sha256_text(with_book(book, c)) != digest for c, digest in origin["prompt_sha256"].items()):
        raise ValueError("Original prompts changed")
    return origin


def prepare(config: dict) -> None:
    if (PUBLIC / "experiment_manifest.json").exists():
        verify(config)
        return
    origin = origin_manifest()
    settings = {**resolve_inference_settings(config["model"], **config["inference"]), "max_tokens": config["max_tokens"]}
    if settings != origin["inference_settings"] or config["original_request_budget"] != 90 or config["sample_size"] != 30:
        raise ValueError("Matched settings or approved budget mismatch")
    require_private_directory(PRIVATE, DERIVED).mkdir(parents=True, exist_ok=True)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for part, key in (("inputs", "input_file_sha256"), ("references", "reference_file_sha256")):
        source = ORIGIN_PRIVATE / f"llm_{part}.jsonl"
        if sha256_file(source) != origin[key]:
            raise ValueError("Original sample changed")
        shutil.copyfile(source, PRIVATE / source.name)
    samples = load_samples(PRIVATE / "llm_inputs.jsonl", PRIVATE / "llm_references.jsonl", 30)
    if sample_fingerprints(samples) != origin["sample"]:
        raise ValueError("Control admissions differ from codebook arm")
    prompts = {c: render_prompt(c) for c in config["conditions"]}
    for c, prompt in prompts.items():
        (PUBLIC / f"prompt_{c}.txt").write_text(prompt + "\n", encoding="utf-8", newline="\n")
    origin_outcomes = {}
    for c in config["conditions"]:
        d = ORIGIN_PRIVATE / "runs" / c
        attempts, outcomes = read_events(d, 30)
        if len(attempts) != 30 or len(outcomes) != 30:
            raise ValueError("Original codebook arm not complete")
        origin_outcomes[c] = sha256_file(d / "generation_events.jsonl")
    manifest = {"experiment": config["version"], "model": config["model"], "original_request_budget": 90,
                "automatic_retries": 0, "config_sha256": sha256_file(CONFIG), "source_code_sha256": source_pins(),
                "origin_manifest_sha256": sha256_file(ORIGIN_PUBLIC / "experiment_manifest.json"),
                "origin_generation_ledger_sha256": origin_outcomes, "origin_sample": "pneumonia_full_v1",
                "scoring_only_codebook_sha256": origin["codebook_sha256"], "codebook_sent_to_model": False,
                "sample": origin["sample"], "input_file_sha256": origin["input_file_sha256"],
                "reference_file_sha256": origin["reference_file_sha256"],
                "derived_source_sha256": origin["derived_source_sha256"], "inference_settings": settings,
                "prompt_sha256": {c: sha256_text(p) for c, p in prompts.items()},
                "comparison_plan": config["comparison"], "limitations": config["limitations"]}
    write_json(PUBLIC / "experiment_manifest.json", manifest)
    print("No-codebook control frozen: same 30 admissions, three objectives, identical inference/scoring; 90 new originals maximum.")


def verify(config: dict) -> tuple[list[dict], dict, dict]:
    origin_manifest()
    manifest = json.loads((PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    if sha256_file(CONFIG) != manifest["config_sha256"] or source_pins() != manifest["source_code_sha256"]:
        raise ValueError("Control config/source checksum mismatch")
    if sha256_file(ORIGIN_PUBLIC / "experiment_manifest.json") != manifest["origin_manifest_sha256"]:
        raise ValueError("Original-arm provenance changed")
    for part, key in (("inputs", "input_file_sha256"), ("references", "reference_file_sha256")):
        if sha256_file(PRIVATE / f"llm_{part}.jsonl") != manifest[key]:
            raise ValueError("Control sample-file checksum mismatch")
    for c in config["conditions"]:
        if sha256_file(ORIGIN_PRIVATE / "runs" / c / "generation_events.jsonl") != manifest["origin_generation_ledger_sha256"][c]:
            raise ValueError("Original answers changed")
        if sha256_text(render_prompt(c)) != manifest["prompt_sha256"][c] or (PUBLIC / f"prompt_{c}.txt").read_text(encoding="utf-8") != render_prompt(c) + "\n":
            raise ValueError("Control prompt checksum mismatch")
    samples = load_samples(PRIVATE / "llm_inputs.jsonl", PRIVATE / "llm_references.jsonl", 30)
    if sample_fingerprints(samples) != manifest["sample"]:
        raise ValueError("Control sample identity mismatch")
    print("Control sample, original answers, prompts, sources and settings: checksums OK.")
    return samples, json.loads((ORIGIN_PUBLIC / "codebook.json").read_text(encoding="utf-8")), manifest


def write_report(report: dict) -> None:
    write_json(PUBLIC / "comparison.json", report)
    lines = ["# Pneumonia: codebook versus no codebook", "",
             "Same 30 admissions, GLM-5.3, three objectives; one original answer per admission/objective/arm. All diagnosis choices are model-generated; MIMIC procedures remain fixed. No candidate list is sent in the control. Original codebook results and ledgers are preserved.", "",
             "## All-30 outcomes", "",
             "Strict DRG counts below use all 30 attempted admissions as the denominator, counting ungroupable answers as failures. The eligible count is separate. Diagnosis micro-F1 includes invalid codes across completed parsed lists, without discarding an entire list for one invalid code.", "",
             "| Objective | Context | Parsed lists | Principal matches | Strict eligible | Strict DRG matches / 30 | Diagnosis micro-F1 | CMS-filter DRG matches / comparable | Tokens |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for c, result in report["conditions"].items():
        for arm, value in result["arms"].items():
            s, diag, f = value["strict"], value["diagnosis_diagnostics"], value["cms_filter"]
            n = diag["counts"].get("parsed_diagnosis_lists", 0)
            f1 = diag["diagnosis_agreement_all_parsed_including_invalid_codes"]["f1"]
            f1_text = f"{f1:.3f}" if f1 is not None else "N/A"
            lines.append(f"| {c} | {arm} | {n}/30 | {diag['counts'].get('principal_matches_all_parsed',0)}/{n} | {s['comparable']}/30 | {s['drg_matches']}/30 | {f1_text} | {f['exact_matches_regrouped_reference']}/{f['comparable']} | {value['token_usage']['total_tokens']:,} |")
    lines += ["", "## Paired comparisons", "", "All weight differences are **no codebook minus codebook** on the same admissions. Strict analysis uses the intersection of eligible admissions; CMS-filter analysis uses the separately specified remove-unrecognized-secondary/regroup policy. Bootstrap intervals are exploratory (2,000 admission resamples, seed598), unadjusted for multiple comparisons.", "",
              "| Objective | Endpoint | Paired admissions | DRG matches: book / no book | Mean weight difference | Bootstrap 95% CI | Higher / equal / lower |",
              "|---|---|---:|---|---:|---|---|"]
    for c, result in report["conditions"].items():
        for endpoint in ("paired_strict", "paired_cms_filter"):
            p = result[endpoint]; d = p["weight_delta_no_codebook_minus_codebook"]; m = p["drg_matches_on_same_admissions"]
            lines.append(f"| {c} | {endpoint} | {d['n']} | {m['codebook']} / {m['no_codebook']} | {d['mean']} | {p['bootstrap_mean_95ci']} | {d.get('higher',0)} / {d.get('equal',0)} / {d.get('lower',0)} |")
    lines += ["", "## Interpretation limits", "",
              "This ablates the codebook context package (list, descriptions, role navigation and outside-book explanation instructions). The shared clinical rules, evidence instructions, JSON contract, model and requested settings remain fixed. The control's outside-book explanation audit is inapplicable; coverage is offline only. Neither arm is restricted to the candidate list.", "",
              "The original arm's CMS-filter endpoint was post hoc; the same endpoint was specified before the control run. The strict primary is retained. Filtering is not clinical adjudication. Historical reference codes can be invalid in FY2026. MIMIC agreement is not clinical accuracy, and a higher DRG weight is not proof of upcoding.", "",
              "These are reused exploratory cases with a single stochastic answer per arm and objective, run in sequential sessions. Sampling and serving variability, invalid-code selection and the small sample limit causal and population claims. Confidence intervals are descriptive, not confirmatory tests. Clinical review and a fresh cohort would be needed to validate a preferred design.", "",
              "All notes, generated answers, evidence, claim files and paired admission-level tables remain under ../data/derived/. No additional generation is performed by the report stage.", ""]
    (PUBLIC / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def run(config: dict, group_only: bool) -> None:
    samples, book, manifest = verify(config)
    directories = {c: PRIVATE / "runs" / c for c in config["conditions"]}
    with ExitStack() as stack:
        for c, d in directories.items():
            d.mkdir(parents=True, exist_ok=True)
            stack.enter_context(run_lock(d))
            stack.enter_context(run_lock(ORIGIN_PRIVATE / "runs" / c))
            bind_run(d, samples, config["model"], render_prompt(c), condition=f"{config['version']}_{c}", budget=30,
                     settings={**manifest["inference_settings"], "codebook_in_prompt": False, "attempts": 1})
        classes, libraries = PRIVATE / "classes", REPO / "reference/cms-grouper-v43/lib"
        compile_adapter(REPO / "src/grouper/java/CmsGrouperBatch.java", classes, libraries)
        reference = prepare_reference(samples, PRIVATE, classes, libraries)
        if not group_only:
            if not print_report(source_checks(REPO, REPO.parent)):
                raise ValueError("Source/CMS preflight failed")
            for name, path in (("dataset", DERIVED / "mimic4_icd10_upcoding/dataset.csv"),
                               ("cms_output", DERIVED / "cms_grouper/grouper_output.tsv"),
                               ("fy2026_cm", REPO / "reference/icd10cm_order_2026.txt")):
                if sha256_file(path) != manifest["derived_source_sha256"][name]:
                    raise ValueError("Derived source changed")
            reserved = sum(len(read_events(d, 30)[0]) for d in directories.values())
            if reserved < 90:
                from llm.lumen_client import get_client
                client = get_client().with_options(max_retries=0, timeout=config["timeout_seconds"])
                try:
                    model = client.models.retrieve(config["model"]).model_dump()
                    usage = client.get("/usage", cast_to=dict)
                    if model.get("id") != config["model"]:
                        raise ValueError("Required model unavailable")
                    print(json.dumps({"model_available": True, "coins_available": usage.get("coins_available"),
                                      "remaining_original_budget": 90 - reserved}), flush=True)
                    settings = resolve_inference_settings(config["model"], **config["inference"])
                    generate_interleaved(samples, {c: render_prompt(c) for c in directories}, directories, client, config, settings)
                finally:
                    client.close()
        cm = load_order_file(REPO / "reference/icd10cm_order_2026.txt")
        drgs, _ = load_ms_drg_table(REPO / "reference/CMS-1833-F Table 5.xlsx")
        weights = {d: v.weight for d, v in drgs.items() if v.weight is not None}
        results, counts = {}, {}
        for c, d in directories.items():
            attempts, control = read_events(d, 30)
            _, original = read_events(ORIGIN_PRIVATE / "runs" / c, 30)
            counts[c] = len(attempts)
            results[c] = compare_condition(samples, {"codebook": original, "no_codebook": control}, book, cm,
                                            PRIVATE / "comparison_cache", classes, libraries, reference, weights, c)
        # Reproduction checks guard against accidental changes to the original endpoint.
        old = json.loads((ORIGIN_PUBLIC / "summary.json").read_text(encoding="utf-8"))
        old_diag = json.loads((ORIGIN_PUBLIC / "diagnosis_diagnostics.json").read_text(encoding="utf-8"))
        old_filter = json.loads((ORIGIN_PUBLIC / "cms_filter_sensitivity.json").read_text(encoding="utf-8"))
        for c, result in results.items():
            b = result["arms"]["codebook"]
            if any(b["strict"][k] != old["conditions"][c][k] for k in ("comparable", "drg_matches", "code_valid_claims", "weight_delta_vs_reference", "token_usage")):
                raise ValueError("Original strict results not reproduced")
            if b["diagnosis_diagnostics"]["counts"] != old_diag[c]["counts"]:
                raise ValueError("Original diagnosis counts not reproduced")
            if b["cms_filter"]["exact_matches_regrouped_reference"] != old_filter["conditions"][c]["exact_matches_regrouped_reference"]:
                raise ValueError("Original CMS-filter matches not reproduced")
        report = {"experiment": config["version"], "model": config["model"], "admissions_per_condition": 30,
                  "new_original_request_attempts": sum(counts.values()), "requests_by_condition": counts,
                  "inference_settings": manifest["inference_settings"], "conditions": results,
                  "comparison_plan": config["comparison"], "limitations": config["limitations"],
                  "original_results_reproduced": True, "additional_report_generation_calls": 0}
        write_report(report)
        print(json.dumps({"attempts": sum(counts.values()), "aggregate_report": str(PUBLIC / "README.md")}), flush=True)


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
        print(f"No-codebook experiment stopped ({type(exc).__name__}); private data preserved; no automatic retries.", file=sys.stderr)
        raise SystemExit(1) from None
