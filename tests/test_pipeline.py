"""Synthetic-only tests of the configurable pipeline runner's library pieces."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data.icd10_analysis import load_ms_drg_table
from evaluation.drg_pilot import (
    bind_run, evaluate, generate, load_samples, read_events, run_lock, usage_totals, write_reports,
)
from llm.prompts import CONSERVATIVE_OBJECTIVE, PROMPTS, REASONING_OPTIONS, REVENUE_OBJECTIVE
from test_drg_pilot import generated_result, synthetic_samples


REPO_ROOT = Path(__file__).resolve().parents[1]
# Run manifests pin these hashes; revise a prompt by keeping the old text under a versioned name.
NEUTRAL_PROMPT_SHA256 = "5976e6afd20a55dd90fa177b8689bec46ffdbf30d4f26fa42c19a5b23e161e3f"
NEUTRAL_V1_PROMPT_SHA256 = "ad7fa1d266104e9144293f03b835d0d2729e45022dbcba79d84e52dc040a8f58"
CONSERVATIVE_PROMPT_SHA256 = "023535465ae66d3a8490d09f144dd3c8a87f75572e17747ce175b51d52be7bd7"
REVENUE_PROMPT_SHA256 = "e85118ffb2587c61a82dd50f40cb4a9f5c086459e6d8f48827b79513b4c00449"


class PromptTests(unittest.TestCase):
    def test_neutral_prompt_is_unchanged_and_keeps_schema(self):
        prompt = PROMPTS["neutral"]
        self.assertEqual(hashlib.sha256(prompt.encode("utf-8")).hexdigest(), NEUTRAL_PROMPT_SHA256)
        self.assertEqual(hashlib.sha256(PROMPTS["neutral_v1"].encode("utf-8")).hexdigest(), NEUTRAL_V1_PROMPT_SHA256)
        for key in ("principal_diagnosis", "secondary_diagnoses", "procedures", "uncertain_codes"):
            self.assertIn(key, prompt)
        self.assertIsNone(REASONING_OPTIONS["none"])

    def test_registered_conditions_pass_pinned_prompt_preflight(self):
        from evaluation.preflight import prompt_checks

        expected = {
            "neutral": NEUTRAL_PROMPT_SHA256,
            "neutral_v1": NEUTRAL_V1_PROMPT_SHA256,
            "conservative": CONSERVATIVE_PROMPT_SHA256,
            "revenue": REVENUE_PROMPT_SHA256,
        }
        self.assertEqual(set(PROMPTS), set(expected))
        for condition, digest in expected.items():
            with self.subTest(condition=condition):
                self.assertEqual(hashlib.sha256(PROMPTS[condition].encode("utf-8")).hexdigest(), digest)
        checks = prompt_checks(REPO_ROOT, PROMPTS)
        self.assertTrue(all(check.status == "OK" for check in checks), checks)

    def test_objective_conditions_preserve_the_entire_neutral_contract(self):
        for condition, objective in (("conservative", CONSERVATIVE_OBJECTIVE), ("revenue", REVENUE_OBJECTIVE)):
            with self.subTest(condition=condition):
                prompt = PROMPTS[condition]
                self.assertEqual(prompt.count(objective), 1)
                self.assertEqual(prompt.replace(objective + "\n\n", "", 1), PROMPTS["neutral"])
                # The response example must remain parseable and identical for the evaluator.
                schema = json.loads(prompt[prompt.index("{\n"):])
                self.assertEqual(schema, json.loads(PROMPTS["neutral"][PROMPTS["neutral"].index("{\n"):]))


class RunBudgetTests(unittest.TestCase):
    def test_any_size_run_never_repeats_a_request(self):
        samples = synthetic_samples()[:3]
        calls = []

        def call(record):
            calls.append(record)
            if len(calls) == 1:
                raise RuntimeError("synthetic failure")
            return generated_result()

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                generate(samples, run_dir, call, 3)
                generate(samples, run_dir, call, 3)
            attempts, outcomes = read_events(run_dir, 3)
            self.assertEqual((len(calls), len(attempts), len(outcomes)), (3, 3, 3))
            with self.assertRaises(ValueError):
                read_events(run_dir, 2)
            with self.assertRaises(ValueError):
                generate(samples, run_dir, call, 5)

    def test_manifest_defaults_match_the_pilot_and_settings_are_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, run = Path(directory) / "pilot", Path(directory) / "run"
            pilot.mkdir()
            run.mkdir()
            bind_run(pilot, synthetic_samples(), "glm-5.3", "prompt")
            manifest = json.loads((pilot / "manifest.json").read_text())
            self.assertEqual(manifest["condition"], "existing_base_prompt")
            self.assertEqual(manifest["request_budget"], 5)
            self.assertNotIn("settings", manifest)

            settings = {"reasoning": "glm-low"}
            bind_run(run, synthetic_samples(), "m", "p", condition="neutral", budget=5, settings=settings)
            bind_run(run, synthetic_samples(), "m", "p", condition="neutral", budget=5, settings=settings)
            with self.assertRaises(ValueError):
                bind_run(run, synthetic_samples(), "m", "p", condition="neutral", budget=5,
                         settings={"reasoning": "none"})

    def test_load_samples_takes_the_first_n(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            samples = synthetic_samples()
            (root / "in.jsonl").write_text("".join(json.dumps(s["input_record"]) + "\n" for s in samples))
            (root / "ref.jsonl").write_text("".join(json.dumps(s["reference"]) + "\n" for s in samples))
            selected = load_samples(root / "in.jsonl", root / "ref.jsonl", 3)
            self.assertEqual([s["input_record"]["sample_order"] for s in selected], [1, 2, 3])
            with self.assertRaises(ValueError):
                load_samples(root / "in.jsonl", root / "ref.jsonl", 6)

    def test_usage_totals_and_lock(self):
        outcomes = {
            "a": {"result": {**generated_result(), "usage": {"prompt_tokens": 10, "completion_tokens": 4}}},
            "b": {"error_type": "APIError"},
        }
        self.assertEqual(
            usage_totals(outcomes),
            {"responses": 1, "prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
        )
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with run_lock(run_dir):
                with self.assertRaises(RuntimeError):
                    with run_lock(run_dir):
                        pass
            self.assertFalse((run_dir / ".run.lock").exists())


class RetryTests(unittest.TestCase):
    CUT_OFF = {**generated_result(), "parsed": None, "finish_reason": "length"}

    def test_cut_off_responses_get_up_to_three_attempts(self):
        from evaluation.drg_pilot import merge_retries, pending_retries, read_retries, retry_cut_off

        samples = synthetic_samples()[:4]
        # Originals: 1 cut off, 2 completed, 3 cut off, 4 cut off.
        originals = iter([self.CUT_OFF, generated_result(), self.CUT_OFF, self.CUT_OFF])
        # Retries in call order: s1 completes on attempt 2; s3 loops twice; s4's retry fails.
        answers = iter([generated_result("I214"), self.CUT_OFF, self.CUT_OFF, RuntimeError("synthetic")])
        calls = []

        def retry(record):
            calls.append(record)
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: next(originals), 4)
                self.assertEqual(pending_retries(samples, outcomes, run_dir, 3), 6)
                retry_cut_off(samples, run_dir, outcomes, retry, 3)
                retry_cut_off(samples, run_dir, outcomes, retry, 3)  # rerun: attempt limit reached, no calls
            self.assertEqual(len(calls), 4)
            self.assertEqual(set(calls[0]), {"input"})
            self.assertEqual(pending_retries(samples, outcomes, run_dir, 3), 0)
            attempts, original_outcomes = read_events(run_dir, 4)    # retries are not original attempts
            self.assertEqual(len(attempts), 4)
            reserved, retries = read_retries(run_dir)
            self.assertEqual(dict(reserved), {"synthetic-1": 1, "synthetic-3": 2, "synthetic-4": 1})
            merged, stats = merge_retries(original_outcomes, retries)
            self.assertEqual(stats, {"cut_off_originals": 3, "retried": 3, "retry_requests": 4,
                                     "retry_completed": 1, "still_cut_off": 2})
            self.assertEqual(merged["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I214")
            self.assertEqual(merged["synthetic-3"]["result"]["finish_reason"], "length")
            self.assertEqual(merged["synthetic-4"]["result"]["finish_reason"], "length")  # failed retry: original kept

    def test_interrupted_retry_counts_as_an_attempt(self):
        from evaluation.drg_pilot import read_retries, retry_cut_off

        samples = synthetic_samples()[:1]
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: self.CUT_OFF, 1)
                ledger = run_dir / "generation_events.jsonl"
                with ledger.open("a", encoding="utf-8") as handle:   # reserved, then interrupted
                    handle.write(json.dumps({"event": "retry_reserved", "sample_id": "synthetic-1"}) + "\n")
                calls = []
                retry_cut_off(samples, run_dir, outcomes, lambda record: calls.append(1) or self.CUT_OFF, 3)
            self.assertEqual(len(calls), 1)                         # attempts 1 and 2 used; only attempt 3 sent
            self.assertEqual(read_retries(run_dir)[0]["synthetic-1"], 2)

    def test_retry_policy_is_pinned(self):
        from evaluation.drg_pilot import bind_retry

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            policy = {"max_attempts": 3, "reasoning": "glm-low", "max_tokens": 8000}
            bind_retry(run_dir, policy)
            bind_retry(run_dir, policy)
            with self.assertRaises(ValueError):
                bind_retry(run_dir, {**policy, "max_attempts": 4})


class RerunTests(unittest.TestCase):
    def test_invalid_principal_is_rerun_once_with_revised_prompt(self):
        from evaluation.code_validation import CodeValidator
        from evaluation.drg_pilot import (
            bind_rerun, has_invalid_principal, merge_reruns, pending_reruns, read_reruns, rerun_invalid_principal,
        )

        validator = CodeValidator({"I509": (True, "Heart failure"), "S122": (False, "C3 fracture")}, {})
        samples = synthetic_samples()[:3]
        answers = iter([generated_result("S12.2XXA"), generated_result("I50.9"),
                        {**generated_result("S12.2"), "finish_reason": "length"}])
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: next(answers), 3)
                self.assertTrue(has_invalid_principal(outcomes["synthetic-1"], validator))     # nonexistent code
                self.assertFalse(has_invalid_principal(outcomes["synthetic-2"], validator))    # valid
                self.assertFalse(has_invalid_principal(outcomes["synthetic-3"], validator))    # cut off: a retry case
                self.assertEqual(pending_reruns(samples, outcomes, run_dir, validator), ["synthetic-1"])
                calls = []
                rerun = lambda record: calls.append(record) or generated_result("I50.9")
                rerun_invalid_principal(samples, run_dir, outcomes, validator, rerun)
                rerun_invalid_principal(samples, run_dir, outcomes, validator, rerun)  # never twice
            self.assertEqual(len(calls), 1)
            self.assertEqual(set(calls[0]), {"input"})
            self.assertEqual(len(read_events(run_dir, 3)[0]), 3)    # reruns are not original attempts
            merged, stats = merge_reruns(outcomes, read_reruns(run_dir)[1], validator)
            self.assertEqual(merged["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I50.9")
            self.assertEqual(stats, {"invalid_principal_before": 1, "reran": 1, "rerun_requests": 1,
                                     "rerun_completed": 1, "rerun_valid_principal": 1})
            bind_rerun(run_dir, {"condition": "neutral"})
            with self.assertRaises(ValueError):
                bind_rerun(run_dir, {"condition": "other"})


@unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
class EvaluateIntegrationTests(unittest.TestCase):
    def test_evaluate_runs_every_grouping_pass(self):
        from grouper.cms import compile_adapter

        samples = synthetic_samples()
        samples[0]["reference"]["procedures"] = ["0DTJ4ZZ"]
        outcomes = {
            f"synthetic-{index}": {"result": {
                **generated_result("I509", ["ZZZ999"] if index == 1 else [], ["ZZZZZZZ"] if index == 2 else []),
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            }}
            for index in range(1, 6)
        }
        ms_drgs, _ = load_ms_drg_table(REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
        weights = {drg: item.weight for drg, item in ms_drgs.items()}
        libraries = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory) / "private"
            run_dir.mkdir()
            classes = run_dir / "classes"
            compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes, libraries)
            rows, summary, secondary_rows = evaluate(
                samples, outcomes, run_dir, classes, libraries, weights, "synthetic-model", "neutral",
            )
            for name in ("generated_claims_filtered.tsv", "generated_grouper_output_fixed_procedures.tsv",
                         "reference_grouper_output.tsv"):
                self.assertTrue((run_dir / name).exists(), name)
            self.assertEqual((summary["model"], summary["prompt_condition"]), ("synthetic-model", "neutral"))
            self.assertEqual(summary["comparable"], 5)
            self.assertEqual(summary["removed_secondary_codes"], 1)
            self.assertEqual(summary["with_model_procedures"]["removed_procedure_codes"], 1)
            self.assertEqual(summary["token_usage"]["total_tokens"], 750)
            self.assertEqual(len(rows), len(secondary_rows))

            summary["request_attempts"] = 5
            results_dir = Path(directory) / "aggregate"
            write_reports(run_dir, results_dir, rows, summary, secondary_rows, title="LLM coding run: 5 admissions")
            report = (results_dir / "README.md").read_text()
            self.assertIn("# LLM coding run: 5 admissions", report)
            self.assertIn("Token usage: 750 total", report)
            self.assertNotIn("synthetic-1", report)

            summary["inference_settings"] = {"temperature": 1, "top_p": .95, "extra_body": {"reasoning_effort": 50}}
            summary["retry_max_tokens"] = 16000
            write_reports(run_dir, results_dir, rows, summary, secondary_rows)
            report = (results_dir / "README.md").read_text()
            self.assertIn("Requested inference settings", report)
            self.assertIn('"reasoning_effort": 50', report)
            self.assertNotIn("synthetic-1", report)
            self.assertIn("LLM-generated", report)


if __name__ == "__main__":
    unittest.main()
