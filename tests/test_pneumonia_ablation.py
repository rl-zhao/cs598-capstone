"""Synthetic-only tests of the matched no-codebook control and paired endpoints."""

import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from evaluation.pneumonia_ablation import compare_condition, diagnosis_diagnostics, paired_weights
from evaluation.pneumonia_full import prepare_reference
from grouper.cms import compile_adapter
from llm.inference_options import resolve_inference_settings
from llm.pneumonia_full_prompts import render_prompt as with_book
from llm.pneumonia_no_codebook_prompts import render_prompt
from test_pneumonia_full import BOOK, CM, NOTE, item, parsed, sample

ROOT = Path(__file__).resolve().parents[1]


class AblationTests(unittest.TestCase):
    def test_only_book_specific_context_removed_from_frozen_prompt(self):
        for condition in ("neutral", "conservative", "revenue"):
            full = with_book(BOOK, condition)
            control = render_prompt(condition)
            self.assertEqual(full.split("\n\n")[0], control.split("\n\n")[0])
            before = full[full.index("CODING RULES\n"):full.index("CODEBOOK (P =")].rstrip()
            after = control[control.index("CODING RULES\n"):control.index("RESPONSE FORMAT\n")].rstrip()
            self.assertEqual(before.replace(" Do not copy all codebook candidates.", ""), after)
            self.assertEqual(full[full.index("RESPONSE FORMAT\n"):], control[control.index("RESPONSE FORMAT\n"):])
            self.assertNotIn("J189", control)
            self.assertNotIn("codebook", control.lower())
            self.assertNotIn("pneumonia", control.lower())

    def test_control_settings_and_approved_budget_match_original(self):
        configs = [json.loads((ROOT / f"configs/{name}.json").read_text()) for name in ("pneumonia_full_v1", "pneumonia_no_codebook_v1")]
        a, b = configs
        for key in ("sample_size", "model", "conditions", "original_request_budget", "max_tokens", "timeout_seconds", "quote_policy", "procedures", "primary_grouping_eligibility"):
            self.assertEqual(a[key], b[key])
        self.assertEqual(b["original_request_budget"], 90)
        self.assertEqual(resolve_inference_settings(a["model"], **a["inference"]), resolve_inference_settings(b["model"], **b["inference"]))

    def test_paired_endpoint_uses_intersection_and_correct_direction(self):
        def row(weight, drg="193"):
            return {"weight": weight, "drg": drg, "reference_drg": "193"}
        result = paired_weights({"one": row(1), "book_only": row(9)}, {"one": row(2, "194"), "control_only": row(8)})
        self.assertEqual(result["weight_delta_no_codebook_minus_codebook"]["n"], 1)
        self.assertEqual(result["weight_delta_no_codebook_minus_codebook"]["mean"], 1)
        self.assertEqual(result["drg_matches_on_same_admissions"], {"codebook": 1, "no_codebook": 0})

    def test_invalid_secondary_stays_in_all_answer_diagnosis_metrics(self):
        answer = parsed(); answer["secondary_diagnoses"] = [item("N17")]
        outcomes = {"synthetic-1": {"result": {"parsed": answer, "finish_reason": "stop"}}}
        result, _ = diagnosis_diagnostics([sample()], outcomes, BOOK, CM)
        self.assertEqual(result["counts"]["parsed_diagnosis_lists"], 1)
        self.assertEqual(result["counts"]["generated_diagnosis_occurrences"], 2)
        self.assertEqual(result["diagnosis_agreement_all_parsed_including_invalid_codes"]["added"], 1)
        self.assertNotIn("synthetic-1", json.dumps(result))

    def test_runner_imports_without_io_or_inference(self):
        spec = importlib.util.spec_from_file_location("ablation_runner", ROOT / "scripts/run_pneumonia_no_codebook.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(module.run))


@unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
class CmsAblationTests(unittest.TestCase):
    def test_same_cms_policy_both_arms_and_private_rows_not_exported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); classes = root / "classes"; libs = ROOT / "reference/cms-grouper-v43/lib"
            compile_adapter(ROOT / "src/grouper/java/CmsGrouperBatch.java", classes, libs)
            samples = [sample()]
            reference = prepare_reference(samples, root, classes, libs)
            answer = parsed(); invalid = copy.deepcopy(answer); invalid["secondary_diagnoses"] = [item("ZZZ999")]
            def outcomes(p):
                return {"synthetic-1": {"result": {"parsed": p, "finish_reason": "stop", "usage": {}}}}
            result = compare_condition(samples, {"codebook": outcomes(invalid), "no_codebook": outcomes(answer)}, BOOK, CM,
                                       root / "cache", classes, libs, reference, {"193": 1.3144, "194": .8059, "195": .6285}, "neutral")
            self.assertEqual(result["strict_eligibility"]["no_codebook_only"], 1)
            self.assertEqual(result["paired_strict"]["weight_delta_no_codebook_minus_codebook"]["n"], 0)
            self.assertEqual(result["paired_cms_filter"]["weight_delta_no_codebook_minus_codebook"]["mean"], 0)
            self.assertNotIn("synthetic-1", json.dumps(result))
            self.assertNotIn(NOTE, json.dumps(result))


if __name__ == "__main__":
    unittest.main()
