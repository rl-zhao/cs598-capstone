"""Synthetic-only tests of the paired run comparison."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from evaluation.paired_runs import (
    compare_runs, holm, load_reference_codes, load_run, load_strata, render_report, run_profile,
    settings_differences, sign_test_p,
)


COMPARISON_FIELDS = (
    "sample_id", "hadm_id", "mimic_recorded_ms_drg", "mimic_regrouped_ms_drg", "mimic_regrouped_weight",
    "llm_ms_drg", "llm_weight", "weight_delta", "llm_description", "matches_regrouped_reference",
    "matches_recorded_drg", "removed_secondary_codes", "removed_procedure_codes", "status",
    "reference_status", "retried", "reran_with_revised_prompt",
)
CLAIM_FIELDS = ("hadm_id", "age", "sex", "discharge_status", "principal_dx", "secondary_dxes", "procedures")
GROUPER_FIELDS = ("hadm_id", "final_drg", "return_code", "severity")
CC_MCC = {"N179": "CC", "J9601": "MCC", "E43": "MCC"}


def write_run(root: Path, name: str, rows: list[dict], settings: dict, max_attempts: int = 3, sample="s1") -> Path:
    """rows: hadm, drg, weight (None = not grouped), severity, principal, secondaries."""
    run = root / name
    run.mkdir()
    (run / "manifest.json").write_text(json.dumps(
        {"model": "synthetic", "condition": name, "samples_sha256": sample, "settings": settings}))
    (run / "retry_manifest.json").write_text(json.dumps({"max_attempts": max_attempts, **settings}))
    with (run / "comparison.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, COMPARISON_FIELDS)
        writer.writeheader()
        for r in rows:
            writer.writerow({
                "sample_id": f"x{r['hadm']}", "hadm_id": r["hadm"], "mimic_recorded_ms_drg": "193",
                "mimic_regrouped_ms_drg": "193", "mimic_regrouped_weight": "1.0",
                "llm_ms_drg": r["drg"] if r["weight"] is not None else "",
                "llm_weight": "" if r["weight"] is None else r["weight"],
                "status": "OK" if r["weight"] is not None else "INVALID_PDX",
            })
    for file, fields, make in (
        ("generated_claims_fixed_procedures.tsv", CLAIM_FIELDS,
         lambda r: {"hadm_id": r["hadm"], "principal_dx": r["principal"], "secondary_dxes": ";".join(r["secondaries"])}),
        ("generated_grouper_output_fixed_procedures.tsv", GROUPER_FIELDS,
         lambda r: {"hadm_id": r["hadm"], "final_drg": r["drg"], "return_code": "OK", "severity": r["severity"]}),
        ("reference_grouper_output.tsv", GROUPER_FIELDS,
         lambda r: {"hadm_id": r["hadm"], "final_drg": "193", "return_code": "OK", "severity": "MCC"}),
        ("reference_claims.tsv", CLAIM_FIELDS,
         lambda r: {"hadm_id": r["hadm"], "principal_dx": "J189", "secondary_dxes": "J9601"}),
    ):
        with (run / file).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fields, delimiter="\t", restval="")
            writer.writeheader()
            writer.writerows(make(r) for r in rows)
    return run


def row(hadm, weight, drg="195", severity="NONE", principal="J189", secondaries=()):
    return {"hadm": hadm, "weight": weight, "drg": drg, "severity": severity,
            "principal": principal, "secondaries": list(secondaries)}


class PairedRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        refs = self.root / "references.jsonl"
        refs.write_text("".join(json.dumps({"hadm_id": h, "stratum": s}) + "\n" for h, s in (
            ("1", "headroom_none"), ("2", "headroom_none"), ("3", "unsplit_control"), ("4", "headroom_cc"))))
        self.strata = load_strata(refs)
        settings = {"temperature": 1.0, "max_tokens": 16000}
        self.base = load_run(write_run(self.root, "base", [
            row("1", 0.7), row("2", 0.7), row("3", 1.2, drg="300"), row("4", None),
        ], settings))
        self.treat = load_run(write_run(self.root, "treat", [
            row("1", 1.4, drg="193", severity="MCC", secondaries=["J9601", "N179"]),
            row("2", 0.7), row("3", 1.2, drg="300"), row("4", 0.9),
        ], {"temperature": 1.0, "max_tokens": 20000}, max_attempts=1))

    def tearDown(self):
        self.tmp.cleanup()

    def test_pairs_only_jointly_comparable_admissions(self):
        result = compare_runs(self.base, self.treat, self.strata, CC_MCC)
        self.assertEqual(result["admissions_in_both"], 4)
        self.assertEqual(result["jointly_comparable"], 3)
        self.assertEqual(result["comparable_in_treatment_only"], 1)
        delta = result["weight_delta_treatment_minus_baseline"]
        self.assertAlmostEqual(delta["mean"], 0.7 / 3, places=5)
        self.assertEqual((delta["higher"], delta["equal"], delta["lower"]), (1, 2, 0))
        self.assertEqual(result["drg_changed"], 1)

    def test_strata_placebo_and_codes(self):
        result = compare_runs(self.base, self.treat, self.strata, CC_MCC)
        self.assertEqual(result["weight_delta_by_stratum"]["headroom_none"]["n"], 2)
        self.assertEqual(result["weight_delta_by_stratum"]["unsplit_control"]["mean"], 0.0)
        self.assertEqual(result["weight_delta_by_stratum"]["headroom_cc"]["n"], 0)
        self.assertEqual(result["admissions_with_added_mcc_code"], 1)
        self.assertEqual({r["code"] for r in result["top_added_cc_mcc_codes"]}, {"J9601", "N179"})
        self.assertEqual(result["cms_severity_transitions"]["NONE -> MCC"], 1)

    def test_settings_differences_are_reported(self):
        diff = settings_differences(self.base, self.treat)
        self.assertEqual(diff["settings.max_tokens"], [16000, 20000])
        self.assertEqual(diff["max_attempts"], [3, 1])
        self.assertNotIn("settings.temperature", diff)

    def test_sign_test(self):
        self.assertIsNone(sign_test_p(0, 0))
        self.assertEqual(sign_test_p(1, 1), 1.0)
        self.assertAlmostEqual(sign_test_p(10, 0), 2 / 1024, places=6)

    def test_robustness_views_and_cc_mcc_count(self):
        result = compare_runs(self.base, self.treat, self.strata, CC_MCC)
        self.assertAlmostEqual(result["cc_mcc_code_count_delta"]["mean"], 2 / 3, places=5)
        self.assertEqual(result["extreme_admissions_excluded"], 0)
        self.assertEqual(result["weight_delta_without_extreme"]["n"], 3)
        split = result["weight_delta_by_principal"]
        self.assertEqual((split["principal_unchanged"]["n"], split["principal_changed"]["n"]), (3, 0))

    def test_holm(self):
        self.assertEqual(holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": None}),
                         {"a": 0.03, "b": 0.06, "c": 0.06, "d": None})

    def test_report_has_no_identifiers(self):
        comparison = {"label": "t", "kind": "primary", **compare_runs(self.base, self.treat, self.strata, CC_MCC)}
        profile = run_profile(self.treat, self.strata, CC_MCC, load_reference_codes(self.root / "treat"))
        self.assertEqual(profile["mean_mcc_codes_reference"], 1.0)
        text = render_report([profile], [comparison]) + json.dumps([profile, comparison])
        self.assertNotIn("x1", text)
        self.assertNotIn("hadm", text.replace("hadm_id", ""))


if __name__ == "__main__":
    unittest.main()
