#!/usr/bin/env python3
"""Post hoc CMS-recognition-filter diagnostic; no model or network requests.

Reuses the legacy full pipeline's filter/regroup policy. Strict full-v1
code-validity results remain primary and are never overwritten by this diagnostic.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
PRIVATE = REPO.parent / "data/derived/pneumonia_full_v1"
PUBLIC = REPO / "results/pneumonia_full_v1"
sys.path.insert(0, str(REPO / "src"))

from data.icd10_analysis import load_ms_drg_table  # noqa: E402
from evaluation.drg_pilot import evaluate, load_samples, read_events, run_lock  # noqa: E402
from evaluation.pneumonia_focused import paired_comparisons  # noqa: E402
from evaluation.preflight import sample_fingerprints, sha256_file  # noqa: E402
from grouper.cms import compile_adapter  # noqa: E402


def main() -> None:
    manifest = json.loads((PUBLIC / "experiment_manifest.json").read_text(encoding="utf-8"))
    samples = load_samples(PRIVATE / "llm_inputs.jsonl", PRIVATE / "llm_references.jsonl", 30)
    if sample_fingerprints(samples) != manifest["sample"]:
        raise ValueError("Sensitivity sample mismatch")
    drgs, _ = load_ms_drg_table(REPO / "reference/CMS-1833-F Table 5.xlsx")
    weights = {code: item.weight for code, item in drgs.items() if item.weight is not None}
    classes = PRIVATE / "classes"
    libraries = REPO / "reference/cms-grouper-v43/lib"
    compile_adapter(REPO / "src/grouper/java/CmsGrouperBatch.java", classes, libraries)
    summaries, tables = {}, {}
    with run_lock(PRIVATE / "runs/neutral"), run_lock(PRIVATE / "runs/conservative"), run_lock(PRIVATE / "runs/revenue"):
        for condition in ("neutral", "conservative", "revenue"):
            attempts, originals = read_events(PRIVATE / "runs" / condition, 30)
            if len(attempts) != 30 or len(originals) != 30:
                raise ValueError("Sensitivity requires the completed authorized 90-attempt pilot")
            outcomes = {}
            for sid, outcome in originals.items():
                result = outcome.get("result")
                if isinstance(result, dict) and isinstance(result.get("parsed"), dict):
                    # Unreported candidates and procedure metadata are outside the CM task.
                    # Principal/secondary code values are untouched, and no source ledger is edited.
                    parsed = {**result["parsed"], "uncertain_codes": [], "procedures": []}
                    outcomes[sid] = {**outcome, "result": {**result, "parsed": parsed}}
                else:
                    outcomes[sid] = outcome
            directory = PRIVATE / "runs" / condition / "cms_filter_sensitivity"
            directory.mkdir(exist_ok=True)
            rows, summary, _ = evaluate(samples, outcomes, directory, classes, libraries, weights,
                                         "glm-5.3", "pneumonia_full_v1_" + condition)
            summary["request_attempts"] = len(attempts)
            summaries[condition] = {k: summary[k] for k in (
                "admissions", "request_attempts", "comparable", "exact_matches_regrouped_reference", "status_counts",
                "removed_secondary_codes", "claims_with_removed_codes", "unrecognized_principal_diagnoses",
                "weight_delta_vs_regrouped_reference",
            )}
            tables[condition] = {r["sample_id"]: {"weight": r["llm_weight"], "selected": []} for r in rows if r["status"] == "OK" and r["llm_weight"] is not None}
    paired = paired_comparisons(tables)
    for value in paired.values():
        value.pop("selected_code_sets_differ", None)  # this diagnostic compares weights only
    report = {
        "post_hoc": True, "additional_generation_calls": 0,
        "policy": "Legacy CMS recognition filtering: remove CMS-unrecognized secondary codes and regroup; retain principal code; fixed reference procedures. This is not global FY2026 billability validation or clinical adjudication.",
        "original_answers_changed": False, "strict_primary_overwritten": False,
        "analysis_script_sha256": sha256_file(Path(__file__)),
        "conditions": summaries, "paired_comparisons": paired,
    }
    (PUBLIC / "cms_filter_sensitivity.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Local sensitivity stopped ({type(exc).__name__}); no inference requests were made.", file=sys.stderr)
        raise SystemExit(1) from None
