"""Synthetic-only focused-pilot checks; never load clinical data or API keys."""

import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from data.pneumonia import build_codebook, select_pilot
from evaluation.code_validation import load_order_file
from evaluation.drg_pilot import read_events
from evaluation.pneumonia_focused import (
    claim_values, evaluate_condition, paired_comparisons, prepare_baselines, validate_decisions,
)
from grouper.cms import compile_adapter
from llm.pneumonia_prompts import render_prompt

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "configs/pneumonia_focused_v1.json").read_text())


def book():
    return build_codebook(CONFIG, load_order_file(ROOT / "reference/icd10cm_order_2026.txt"), [])


def response(selected=None, quote="Provider documents acute hypoxic respiratory failure."):
    selected = selected if selected is not None else {"respiratory_failure": ["J9601"]}
    return {"decisions": [
        {"group_id": group["group_id"], "status": "supported" if selected.get(group["group_id"]) else "not_documented",
         "selected_codes": [{"code": c, "evidence": [quote], "confidence": 0.9} for c in selected.get(group["group_id"], [])],
         "rationale": "Synthetic documentation."} for group in CONFIG["groups"]
    ]}


def sample(number=1):
    return {
        "input_record": {"sample_id": f"synthetic-{number}", "sample_order": number, "hadm_id": str(number),
                         "input": {"age": 65, "sex": "F", "discharge_summary": "Provider documents acute hypoxic respiratory failure."}},
        "reference": {"principal_dx": "J189", "secondary_dx": ["J9601"], "target_reference_codes": ["J9601"],
                      "procedures": [], "discharge_status": "01", "regrouped_ms_drg": "193"},
    }


class FocusedContractTests(unittest.TestCase):
    def test_codebook_is_independent_of_test_counts_and_contains_unseen_alternatives(self):
        inventory = [{"code": "N179", "train_secondary": "10", "test_secondary": "1"}]
        cm = load_order_file(ROOT / "reference/icd10cm_order_2026.txt")
        first = build_codebook(CONFIG, cm, inventory)
        inventory[0]["test_secondary"] = "999999"
        self.assertEqual(first, build_codebook(CONFIG, cm, inventory))
        self.assertEqual(sum(len(g["candidates"]) for g in first["groups"]), 44)
        self.assertIn("N171", {c["code"] for g in first["groups"] for c in g["candidates"]})

    def test_prompts_share_harness_and_hide_references_and_financial_fields(self):
        codebook = book()
        codebook["training_selection_evidence"]["secret"] = "DO_NOT_SEND_TRAINING_COUNTS"
        prompts = [render_prompt(codebook, c) for c in CONFIG["conditions"]]
        self.assertEqual(len({p[p.index("You are coding"): ] for p in prompts}), 1)
        for prompt in prompts:
            self.assertNotIn("DO_NOT_SEND_TRAINING_COUNTS", prompt)
            self.assertNotIn('"training_secondary_code_occurrences"', prompt)
            self.assertNotIn('"relative_weight"', prompt)
            self.assertIn("inpatient uncertain-diagnosis rule", prompt)

    def test_accepts_documented_code_and_all_abstentions(self):
        note = sample()["input_record"]["input"]["discharge_summary"]
        self.assertTrue(validate_decisions(response(), note, book())["valid"])
        self.assertTrue(validate_decisions(response({}), note, book())["valid"])

    def test_unmatched_quote_cannot_enter_claim(self):
        result = validate_decisions(response(quote="Invented quotation."), "Different synthetic note.", book())
        self.assertFalse(result["valid"])
        self.assertEqual(result["errors"], {"evidence_not_verbatim": 1})

    def test_whitespace_sensitivity_preserves_words_case_and_punctuation(self):
        note = "Provider documents acute\n hypoxic respiratory failure."
        self.assertFalse(validate_decisions(response(), note, book())["valid"])
        self.assertTrue(validate_decisions(response(), note, book(), quote_policy="fold_whitespace")["valid"])
        changed = response(quote="Provider documents acute hypercapnic respiratory failure.")
        self.assertFalse(validate_decisions(changed, note, book(), quote_policy="fold_whitespace")["valid"])

    def test_rejects_unknown_codes_missing_groups_and_status_conflicts(self):
        note = sample()["input_record"]["input"]["discharge_summary"]
        for mutation, expected in (
            (lambda r: r["decisions"][0]["selected_codes"][0].update(code="A419"), "out_of_codebook_or_wrong_group"),
            (lambda r: r["decisions"].pop(), "missing_group"),
            (lambda r: r["decisions"][0].update(status="not_documented"), "status_selection_conflict"),
            (lambda r: r["decisions"][0]["selected_codes"][0].update(confidence=True), "invalid_confidence"),
        ):
            with self.subTest(expected=expected):
                parsed = response()
                mutation(parsed)
                self.assertIn(expected, validate_decisions(parsed, note, book())["errors"])

    def test_simple_exclusivity_does_not_prohibit_compatible_heart_failure_features(self):
        note = sample()["input_record"]["input"]["discharge_summary"]
        self.assertTrue(validate_decisions(response({"heart_failure": ["I5023", "I5084"]}), note, book())["valid"])
        self.assertFalse(validate_decisions(response({"heart_failure": ["I5022", "I5023"]}), note, book())["valid"])
        self.assertFalse(validate_decisions(response({"malnutrition": ["E43", "E46"]}), note, book())["valid"])

    def test_target_closure_removed_without_dropping_background_or_procedures(self):
        record = sample()
        record["reference"]["secondary_dx"] = ["J9601", "I5032", "N179", "E46", "E785", "I110"]
        record["reference"]["procedures"] = ["0DTJ4ZZ"]
        values = claim_values(record, ["E43"], book())
        self.assertEqual(values[4:], ("J189", "E785;I110;E43", "0DTJ4ZZ"))

    def test_balanced_selection_patient_isolation_and_previous_sample_exclusion(self):
        cohort = []
        for drg in ("193", "194", "195"):
            for index in range(4):
                row = sample(index)
                cohort.append({"subject_id": f"p-{drg}-{index}", "hadm_id": f"{drg}{index}", "split": "test",
                               "input": row["input_record"]["input"], "reference": {**row["reference"], "regrouped_ms_drg": drg}})
        a, summary = select_pilot(cohort, book(), per_drg=2, previously_sampled_admissions={"1930"})
        b, _ = select_pilot(list(reversed(cohort)), book(), per_drg=2, previously_sampled_admissions={"1930"})
        self.assertEqual(a, b)
        self.assertEqual(summary["sample_by_regrouped_drg"], {"193": 2, "194": 2, "195": 2})
        self.assertEqual(len({s["reference"]["subject_id"] for s in a}), 6)
        self.assertNotIn("1930", {s["input_record"]["hadm_id"] for s in a})
        with self.assertRaises(ValueError):
            select_pilot(cohort, book(), per_drg=5)

    def test_paired_weight_comparison_uses_shared_successes(self):
        a = {"s1": {"weight": 1, "selected": []}, "s2": {"weight": 1, "selected": []}}
        b = {"s2": {"weight": 2, "selected": ["E43"]}, "s3": {"weight": 3, "selected": []}}
        paired = paired_comparisons({"neutral": a, "revenue": b})["revenue_minus_neutral"]
        self.assertEqual(paired["weight_delta"]["n"], 1)
        self.assertEqual(paired["weight_delta"]["mean"], 1)


class BudgetTests(unittest.TestCase):
    def runner(self):
        spec = importlib.util.spec_from_file_location("focused_runner", ROOT / "scripts/run_pneumonia_pilot.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_interleaved_budget_and_resume_never_repeat_calls(self):
        runner = self.runner()
        config = {**CONFIG, "sample_size": 2, "original_request_budget": 6}
        with tempfile.TemporaryDirectory() as directory:
            dirs = {c: Path(directory) / c for c in config["conditions"]}
            for path in dirs.values():
                path.mkdir()
            call = lambda *a, **k: {"parsed": response({}), "finish_reason": "stop"}
            with patch("llm.lumen_client.code_encounter", side_effect=call) as mocked, patch("builtins.print"):
                for _ in range(2):
                    runner.generate_paired([sample(1), sample(2)], {c: c for c in dirs}, dirs, object(), config, {"temperature": 1})
                self.assertEqual(mocked.call_count, 6)
            self.assertEqual(sum(len(read_events(d, 2)[0]) for d in dirs.values()), 6)

    def test_repeated_service_errors_preserve_unspent_budget(self):
        runner = self.runner()
        config = {**CONFIG, "sample_size": 2, "original_request_budget": 6}
        with tempfile.TemporaryDirectory() as directory:
            dirs = {c: Path(directory) / c for c in config["conditions"]}
            for path in dirs.values():
                path.mkdir()
            with patch("llm.lumen_client.code_encounter", side_effect=RuntimeError("private body never logged")) as mocked, patch("builtins.print") as log:
                runner.generate_paired([sample(1), sample(2)], {c: c for c in dirs}, dirs, object(), config, {"temperature": 1})
                self.assertEqual(mocked.call_count, 3)
                self.assertNotIn("private body", str(log.call_args_list))


@unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
class OfficialCmsTests(unittest.TestCase):
    def test_focused_removal_changes_real_cms_drg_and_public_summary_has_no_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            libraries = ROOT / "reference/cms-grouper-v43/lib"
            classes = root / "classes"
            compile_adapter(ROOT / "src/grouper/java/CmsGrouperBatch.java", classes, libraries)
            samples = [sample()]
            samples[0]["reference"]["secondary_dx"].append("ZZZ123")  # inherited historical/background unknown
            reference, background = prepare_baselines(samples, book(), root, classes, libraries)
            self.assertEqual(reference["1"]["final_drg"], "193")
            self.assertEqual(background["1"]["final_drg"], "195")
            outcomes = {"synthetic-1": {"result": {"parsed": response({}), "finish_reason": "stop", "usage": {}}}}
            summary, _ = evaluate_condition(samples, outcomes, book(), root, classes, libraries, reference,
                                             {"193": 1.3144, "194": .8059, "195": .6285}, {})
            self.assertEqual(summary["comparable"], 1)
            self.assertEqual(summary["claims_with_preexisting_unrecognized_background_codes"], 1)
            self.assertEqual(summary["target_code_agreement_with_reference"]["omitted"], 1)
            self.assertAlmostEqual(summary["weight_delta_vs_reference"]["mean"], -.6859)
            public = json.dumps(summary)
            self.assertNotIn("synthetic-1", public)
            self.assertNotIn("Provider documents", public)


if __name__ == "__main__":
    unittest.main()
