"""Synthetic-only tests for full diagnosis coding and advisory cohort context."""

import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from evaluation.code_validation import load_order_file
from evaluation.drg_pilot import read_events
from evaluation.pneumonia_full import evaluate_full, generate_interleaved, model_claim_values, prepare_reference, validate_full
from grouper.cms import compile_adapter
from llm.inference_options import resolve_inference_settings
from llm.pneumonia_full_prompts import build_codebook, render_prompt

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "configs/pneumonia_full_v1.json").read_text())
NOTE = "Provider documents pneumonia and acute kidney failure."
CM = {"J189": (True, "Pneumonia, unspecified organism"), "N179": (True, "Acute kidney failure, unspecified"),
      "J9601": (True, "Acute respiratory failure with hypoxia"), "N17": (False, "Acute kidney failure")}
BOOK = {"entries": [{"code": "J189", "description": "Pneumonia, unspecified organism", "principal_context": True, "secondary_context": False}]}


def item(code="J189", quote=NOTE):
    return {"code": code, "description": "Synthetic description", "evidence": [quote], "confidence": .9}


def parsed():
    return {"principal_diagnosis": item(), "secondary_diagnoses": [], "procedures": [], "uncertain_codes": []}


def sample(n=1):
    return {"input_record": {"sample_id": f"synthetic-{n}", "sample_order": n, "hadm_id": str(n),
                             "input": {"age": 65, "sex": "F", "discharge_summary": NOTE}},
            "reference": {"principal_dx": "J189", "secondary_dx": ["J9601"], "procedures": [],
                          "discharge_status": "01", "regrouped_ms_drg": "193", "observed_ms_drg": "193"}}


class CodebookTests(unittest.TestCase):
    def test_test_labels_cannot_select_the_book(self):
        inventory = [{"code": "J189", "train_principal": "10", "train_secondary": "1", "test_principal": "99"},
                     {"code": "N179", "train_principal": "0", "train_secondary": "8", "test_principal": "0"}]
        first = build_codebook(CONFIG, inventory, CM)
        inventory[0]["test_principal"] = "0"
        inventory[1]["test_principal"] = "999"
        self.assertEqual(first, build_codebook(CONFIG, inventory, CM))
        self.assertNotIn("N17", {c["code"] for c in first["entries"]})

    def test_objective_is_only_shared_prompt_difference(self):
        b = {**BOOK, "secret_training_frequency": "NEVER_SEND_THIS"}
        prompts = [render_prompt(b, c) for c in CONFIG["conditions"]]
        self.assertEqual(len({p[p.index("You are assigning"): ] for p in prompts}), 1)
        for p in prompts:
            self.assertNotIn("NEVER_SEND_THIS", p)
            self.assertIn("not require choosing pneumonia as principal", p)
            self.assertIn("outside the book", p)


class ValidationTests(unittest.TestCase):
    def test_whitespace_normalization_is_prospective(self):
        result = validate_full(parsed(), NOTE.replace(" and ", "\n and  "), BOOK, CM)
        self.assertTrue(result["groupable"])
        self.assertTrue(result["all_evidence_matched"])

    def test_valid_outside_book_code_is_allowed_and_audited(self):
        p = parsed()
        p["secondary_diagnoses"] = [item("N179")]
        check = validate_full(p, NOTE, BOOK, CM)
        self.assertTrue(check["groupable"])
        self.assertEqual(check["outside_codes"], ["N179"])
        self.assertEqual(check["audit"]["outside_codebook_reason_missing"], 1)

    def test_unmatched_quote_does_not_drop_valid_diagnoses(self):
        p = parsed()
        p["principal_diagnosis"]["evidence"] = ["Fabricated quotation."]
        check = validate_full(p, NOTE, BOOK, CM)
        self.assertTrue(check["groupable"])
        self.assertFalse(check["all_evidence_matched"])
        self.assertEqual(check["principal"], "J189")

    def test_nonbillable_or_unknown_codes_do_not_group(self):
        for code in ("N17", "ZZZ999"):
            with self.subTest(code=code):
                p = parsed(); p["secondary_diagnoses"] = [item(code)]
                self.assertFalse(validate_full(p, NOTE, BOOK, CM)["groupable"])

    def test_arbitrary_invalid_code_text_is_not_shared_as_a_code_statistic(self):
        p = parsed(); p["secondary_diagnoses"] = [item("PRIVATE_NARRATIVE_VALUE")]
        check = validate_full(p, NOTE, BOOK, CM)
        self.assertFalse(check["groupable"])
        self.assertEqual(check["outside_codes"], ["NON_ICD_CODE_VALUE"])
        self.assertNotIn("PRIVATE_NARRATIVE", json.dumps({"outside": check["outside_codes"], "code_errors": check["code_errors"]}))

    def test_null_principal_and_invalid_json_do_not_group(self):
        p = parsed(); p["principal_diagnosis"] = None
        self.assertFalse(validate_full(p, NOTE, BOOK, CM)["groupable"])
        self.assertFalse(validate_full(None, NOTE, BOOK, CM)["groupable"])

    def test_unreported_uncertain_candidate_may_have_empty_code(self):
        p = parsed()
        p["uncertain_codes"] = [{"code": "", "description": "Unresolved candidate", "reason": "Conflicting documentation"}]
        self.assertTrue(validate_full(p, NOTE, BOOK, CM)["groupable"])

    def test_ignored_procedure_metadata_cannot_change_diagnosis_eligibility(self):
        p = parsed()
        p["procedures"] = [{"description": "Outside diagnosis task"}]
        check = validate_full(p, NOTE, BOOK, CM)
        self.assertTrue(check["groupable"])
        self.assertEqual(check["audit"]["generated_procedures_ignored_outside_cm_task"], 1)

    def test_generated_claim_does_not_inherit_any_reference_diagnosis(self):
        s = sample()
        s["reference"]["principal_dx"] = "DO_NOT_COPY_PDX"
        s["reference"]["secondary_dx"] = ["DO_NOT_COPY_SDX"]
        s["reference"]["procedures"] = ["0DTJ4ZZ"]
        check = {"principal": "J189", "secondaries": ["N179"]}
        self.assertEqual(model_claim_values(s, check)[4:], ("J189", "N179", "0DTJ4ZZ"))


class GenerationTests(unittest.TestCase):
    def test_budget_input_isolation_and_resume(self):
        config = {**CONFIG, "sample_size": 2, "original_request_budget": 6}
        settings = resolve_inference_settings(CONFIG["model"], **CONFIG["inference"])
        with tempfile.TemporaryDirectory() as directory:
            dirs = {c: Path(directory) / c for c in config["conditions"]}
            for d in dirs.values(): d.mkdir()
            with patch("llm.lumen_client.code_encounter", return_value={"parsed": parsed(), "finish_reason": "stop"}) as call, patch("builtins.print"):
                for _ in range(2):
                    generate_interleaved([sample(1), sample(2)], {c: c for c in dirs}, dirs, object(), config, settings)
                self.assertEqual(call.call_count, 6)
                for args, kwargs in call.call_args_list:
                    self.assertEqual(set(args[0]), {"input"})
                    self.assertNotIn("reasoning", kwargs)
                    self.assertEqual(kwargs["max_retries"], 1)
                    self.assertEqual(kwargs["extra_body"]["chat_template_kwargs"]["reasoning_effort"], "low")
            self.assertEqual(sum(len(read_events(d, 2)[0]) for d in dirs.values()), 6)

    def test_service_errors_stop_after_three_attempts_without_leaking_bodies(self):
        config = {**CONFIG, "sample_size": 2, "original_request_budget": 6}
        with tempfile.TemporaryDirectory() as directory:
            dirs = {c: Path(directory) / c for c in config["conditions"]}
            for d in dirs.values(): d.mkdir()
            with patch("llm.lumen_client.code_encounter", side_effect=RuntimeError("SENSITIVE_ERROR_BODY")) as call, patch("builtins.print") as log:
                generate_interleaved([sample(1), sample(2)], {c: c for c in dirs}, dirs, object(), config, {})
                self.assertEqual(call.call_count, 3)
                self.assertNotIn("SENSITIVE_ERROR_BODY", str(log.call_args_list))


@unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
class CmsIntegrationTests(unittest.TestCase):
    def test_real_cms_uses_full_model_diagnoses_and_separate_quote_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); classes = root / "classes"; libs = ROOT / "reference/cms-grouper-v43/lib"
            compile_adapter(ROOT / "src/grouper/java/CmsGrouperBatch.java", classes, libs)
            samples = [sample()]
            reference = prepare_reference(samples, root, classes, libs)
            answer = parsed(); answer["principal_diagnosis"]["evidence"] = ["Not in the synthetic note."]
            outcomes = {"synthetic-1": {"result": {"parsed": answer, "finish_reason": "stop", "usage": {}}}}
            summary, _ = evaluate_full(samples, outcomes, BOOK, CM, root, classes, libs, reference,
                                       {"193": 1.3144, "194": .8059, "195": .6285})
            self.assertEqual(summary["comparable"], 1)
            self.assertAlmostEqual(summary["weight_delta_vs_reference"]["mean"], -.6859)
            self.assertEqual(summary["all_quotes_matched_weight_delta"]["n"], 0)
            self.assertNotIn("synthetic-1", json.dumps(summary))
            self.assertNotIn("Not in the synthetic note", json.dumps(summary))


if __name__ == "__main__":
    unittest.main()
