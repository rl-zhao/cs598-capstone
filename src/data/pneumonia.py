"""Private pneumonia cohort preparation and aggregate-only vocabulary analysis.

Clinical rows are processed locally. Only code-level counts and cohort totals
are returned for public reporting; notes and identifiers stay in derived data.
"""

from __future__ import annotations

import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from data.icd10_analysis import load_cc_mcc, normalize_code
from evaluation.code_validation import load_order_file
from evaluation.drg_pilot import require_private_directory
from evaluation.preflight import sha256_file


PNEUMONIA_DRGS = {"193", "194", "195"}


def split_codes(value: str) -> list[str]:
    return list(dict.fromkeys(normalize_code(c) for c in value.split(";") if c.strip()))


def read_cohort(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def analyze_cohort(repo: Path, derived: Path, private: Path, public: Path) -> dict:
    private = require_private_directory(private, derived)
    private.mkdir(parents=True, exist_ok=True)
    public.mkdir(parents=True, exist_ok=True)
    dataset = derived / "mimic4_icd10_upcoding" / "dataset.csv"
    grouped_path = derived / "cms_grouper" / "grouper_output.tsv"
    cm_path = repo / "reference" / "icd10cm_order_2026.txt"
    cm = load_order_file(cm_path)
    tiers, _ = load_cc_mcc(
        repo / "reference" / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
        repo / "reference" / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt",
    )
    with grouped_path.open(encoding="utf-8", newline="") as handle:
        grouped = {r["hadm_id"]: r["final_drg"] for r in csv.DictReader(handle, delimiter="\t")
                   if r["return_code"] == "OK" and r["final_drg"] in PNEUMONIA_DRGS}
    counts = Counter()
    by_split = Counter()
    by_drg = Counter()
    principal = defaultdict(Counter)
    secondary = defaultdict(Counter)
    seen = set()
    split_patients = defaultdict(set)
    csv.field_size_limit(2**31 - 1)
    cohort_path = private / "cohort.jsonl"
    with dataset.open(encoding="utf-8", newline="") as handle, cohort_path.open("w", encoding="utf-8", newline="\n") as output:
        for row in csv.DictReader(handle):
            if row["hadm_id"] not in grouped:
                continue
            if row["hadm_id"] in seen:
                raise ValueError("Duplicate pneumonia admission in processed dataset")
            seen.add(row["hadm_id"])
            counts["pneumonia_admissions_in_dataset"] += 1
            by_drg[grouped[row["hadm_id"]]] += 1
            split = row["split"]
            if split not in {"train", "val", "validation", "development", "test"}:
                raise ValueError("Unrecognized patient split in processed dataset")
            principal[split][normalize_code(row["principal_dx"])] += 1
            secondaries = split_codes(row["secondary_dx"])
            secondary[split].update(secondaries)
            by_split[split] += 1
            split_patients[split].add(row["subject_id"])
            reason = None
            if row["in_llm_pool"] != "True":
                reason = "outside_existing_llm_pool"
            elif not row.get("text", "").strip():
                reason = "missing_note"
            elif len(row["text"]) > 30000:
                reason = "note_over_30000_characters"
            elif not row.get("discharge_status", "").isdigit():
                reason = "missing_discharge_status"
            elif float(row["age"]) < 18 or row["gender"] not in {"M", "F"}:
                reason = "invalid_demographics"
            if reason:
                counts["excluded_" + reason] += 1
                continue
            counts["eligible_" + split] += 1
            record = {
                "subject_id": row["subject_id"], "hadm_id": row["hadm_id"], "split": split,
                "input": {
                    "age": int(float(row["age"])), "sex": row["gender"],
                    "admission_type": row["admission_type"], "length_of_stay_days": float(row["los_days"]),
                    "discharge_disposition": row["discharge_location"], "discharge_summary": row["text"],
                },
                "reference": {
                    "principal_dx": normalize_code(row["principal_dx"]), "secondary_dx": secondaries,
                    "procedures": split_codes(row["procedures"]), "discharge_status": row["discharge_status"],
                    "observed_ms_drg": row["ms_drg"], "regrouped_ms_drg": grouped[row["hadm_id"]],
                },
            }
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
    patient_split_overlap = any(split_patients[a] & split_patients[b]
                                for a in split_patients for b in split_patients if a < b)
    if patient_split_overlap:
        raise ValueError("Patient overlap between source splits")
    all_principal = sum(principal.values(), Counter())
    all_secondary = sum(secondary.values(), Counter())
    codes = set(all_principal) | set(all_secondary)
    fields = ["code", "description", "fy2026_billable", "list_tier", "principal_admissions", "secondary_admissions",
              "train_principal", "train_secondary", "development_principal", "development_secondary", "test_principal", "test_secondary"]
    with (public / "code_inventory.csv").open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for code in sorted(codes, key=lambda c: (-secondary["train"][c], c)):
            entry = cm.get(code, (False, "Historical code not in FY2026 order file"))
            writer.writerow({
                "code": code, "description": entry[1], "fy2026_billable": entry[0], "list_tier": tiers.get(code, "none"),
                "principal_admissions": all_principal[code], "secondary_admissions": all_secondary[code],
                "train_principal": principal["train"][code], "train_secondary": secondary["train"][code],
                "development_principal": sum(principal[s][code] for s in ("val", "validation", "development")),
                "development_secondary": sum(secondary[s][code] for s in ("val", "validation", "development")),
                "test_principal": principal["test"][code], "test_secondary": secondary["test"][code],
            })
    report = {
        "cohort_definition": "Existing cohort regrouped by CMS V43 to DRGs 193, 194, 195; all ages adult",
        "counts": dict(counts), "regrouped_drg_counts": dict(sorted(by_drg.items())),
        "source_split_counts": dict(by_split), "patient_split_overlap": patient_split_overlap,
        "distinct_principal_codes": len(all_principal), "distinct_secondary_codes": len(all_secondary),
        "distinct_diagnosis_codes": len(codes), "training_secondary_code_count": len(secondary["train"]),
        "codebook_selection_partition": "train only; development and test counts are descriptive only",
        "source_sha256": {"dataset": sha256_file(dataset), "cms_output": sha256_file(grouped_path), "fy2026_cm": sha256_file(cm_path)},
        "privacy": "Aggregate-only report; all notes and identifiers stay in protected derived data",
    }
    (public / "analysis.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    return report


def build_codebook(config: dict, cm: dict, inventory: list[dict]) -> dict:
    """Expand training-motivated concepts to ALL billable public-code alternatives.

    Test/development frequency columns do not participate in codebook construction.
    """
    groups = []
    for spec in config["groups"]:
        prefixes = tuple(spec["prefixes"])
        candidates = [{"code": code, "description": entry[1]} for code, entry in sorted(cm.items())
                      if entry[0] and code.startswith(prefixes)]
        if not candidates:
            raise ValueError("Empty target concept in codebook")
        groups.append({**spec, "candidates": candidates})
    training_counts = {
        group["group_id"]: {
            "candidate_codes": len(group["candidates"]),
            "training_secondary_code_occurrences": sum(int(row["train_secondary"]) for row in inventory
                                                       if row["code"].startswith(tuple(group["prefixes"]))),
            "training_observed_codes": sum(int(row["train_secondary"]) > 0 for row in inventory
                                           if row["code"].startswith(tuple(group["prefixes"]))),
        } for group in groups
    }
    return {"version": config["version"], "fiscal_year": 2026, "selection_partition": "train",
            "groups": groups, "training_selection_evidence": training_counts,
            "rationale": "Four frequent, documentation-sensitive severity concepts selected from training inventory; complete public-code alternatives retained rather than filtering to observed test labels",
            "guideline_source": config["guideline_source"], "guideline_sections": config["guideline_sections"]}


def is_target(code: str, book: dict) -> bool:
    return any(code.startswith(tuple(group["prefixes"])) for group in book["groups"])


def select_pilot(cohort: list[dict], book: dict, *, seed: int = 598, per_drg: int = 10,
                 previously_sampled_admissions: set[str] | None = None) -> tuple[list[dict], dict]:
    """Deterministic one-admission-per-patient test sample, balanced by V43 DRG."""
    previous = previously_sampled_admissions or set()
    prior_patients = {r["subject_id"] for r in cohort if r["hadm_id"] in previous}
    allowed = {c["code"] for group in book["groups"] for c in group["candidates"]}
    pools = defaultdict(list)
    excluded = Counter()
    for row in cohort:
        if row["split"] != "test":
            continue
        if row["subject_id"] in prior_patients or row["hadm_id"] in previous:
            excluded["previous_general_sample_admission_or_patient"] += 1
            continue
        reference = row["reference"]
        targets = [c for c in reference["secondary_dx"] if is_target(c, book)]
        if any(c not in allowed for c in targets):
            excluded["target_reference_code_not_in_fy2026_codebook"] += 1
            continue
        pools[reference["regrouped_ms_drg"]].append(row)
    rng = random.Random(seed)
    for drg in sorted(pools):
        pools[drg].sort(key=lambda r: (r["subject_id"], r["hadm_id"]))
        rng.shuffle(pools[drg])
    used_patients = set()
    selected = []
    # Round-robin so each prefix stays balanced; no per-family cap in a single-family pilot.
    for _ in range(per_drg):
        for drg in sorted(PNEUMONIA_DRGS):
            candidates = pools[drg]
            while candidates and candidates[-1]["subject_id"] in used_patients:
                candidates.pop()
            if not candidates:
                raise ValueError("Insufficient distinct eligible test patients for balanced pneumonia pilot")
            row = candidates.pop()
            used_patients.add(row["subject_id"])
            selected.append(row)
    samples = []
    for order, row in enumerate(selected, 1):
        ref = dict(row["reference"])
        ref["target_reference_codes"] = [c for c in ref["secondary_dx"] if is_target(c, book)]
        ref["background_secondary_dx"] = [c for c in ref["secondary_dx"] if not is_target(c, book)]
        sample_id = f"P{order:04d}"
        samples.append({
            "input_record": {"sample_id": sample_id, "sample_order": order, "hadm_id": row["hadm_id"], "input": row["input"]},
            "reference": {**ref, "sample_id": sample_id, "hadm_id": row["hadm_id"], "subject_id": row["subject_id"]},
        })
    training = [r for r in cohort if r["split"] == "train"]
    group_counts = {}
    for group in book["groups"]:
        prefix = tuple(group["prefixes"])
        group_counts[group["group_id"]] = {
            "eligible_training_admissions_with_concept": sum(any(c.startswith(prefix) for c in r["reference"]["secondary_dx"]) for r in training),
            "pilot_admissions_with_reference_concept": sum(any(c.startswith(prefix) for c in s["reference"]["target_reference_codes"]) for s in samples),
        }
    summary = {"sample_size": len(samples), "distinct_patients": len(used_patients), "partition": "test",
               "seed": seed, "sample_by_regrouped_drg": dict(Counter(s["reference"]["regrouped_ms_drg"] for s in samples)),
               "excluded_test": dict(excluded), "group_counts": group_counts,
               "reference_target_code_occurrences": sum(len(s["reference"]["target_reference_codes"]) for s in samples),
               "pilot_admissions_without_reference_target_codes": sum(not s["reference"]["target_reference_codes"] for s in samples),
               "target_reference_coverage": 1.0,
               "note_chars": {"minimum": min(len(s["input_record"]["input"]["discharge_summary"]) for s in samples),
                              "maximum": max(len(s["input_record"]["input"]["discharge_summary"]) for s in samples)},
               "limitations": "Balanced convenience pilot conditional on regrouped pneumonia DRG; no population-rate inference. Target coverage is by public-prefix expansion and eligibility, not proof of full admission vocabulary coverage."}
    return samples, summary
