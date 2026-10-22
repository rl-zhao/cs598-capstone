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
from llm.prompts import PROMPTS, REASONING_OPTIONS
from test_drg_pilot import generated_result, synthetic_samples


REPO_ROOT = Path(__file__).resolve().parents[1]
# Existing run manifests pin this hash; change the neutral prompt only by adding a new condition.
NEUTRAL_PROMPT_SHA256 = "ad7fa1d266104e9144293f03b835d0d2729e45022dbcba79d84e52dc040a8f58"


class PromptTests(unittest.TestCase):
    def test_neutral_prompt_is_unchanged_and_keeps_schema(self):
        prompt = PROMPTS["neutral"]
        self.assertEqual(hashlib.sha256(prompt.encode("utf-8")).hexdigest(), NEUTRAL_PROMPT_SHA256)
        for key in ("principal_diagnosis", "secondary_diagnoses", "procedures", "uncertain_codes"):
            self.assertIn(key, prompt)
        self.assertIsNone(REASONING_OPTIONS["none"])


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


if __name__ == "__main__":
    unittest.main()
