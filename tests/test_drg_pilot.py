"""Synthetic-only tests of the paid-call budget and generated-code grouping."""

import csv
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation.drg_pilot import (
    bind_run, compare_drgs, generate_five, load_five_samples,
    prepare_generated_claims, read_events, require_private_directory, write_reports,
)
from grouper.cms import compile_adapter, run_grouper
from llm.api_key import load_api_key


REPO_ROOT = Path(__file__).resolve().parents[1]


def synthetic_samples():
    return [
        {
            "input_record": {
                "sample_id": f"synthetic-{index}", "hadm_id": str(index), "sample_order": index,
                "input": {"age": 65, "sex": "F", "discharge_summary": "Synthetic clinical text."},
            },
            "reference": {
                "sample_id": f"synthetic-{index}", "hadm_id": str(index),
                "discharge_status": "1", "observed_ms_drg": "293",
                "observed_ms_drg_desc": "Synthetic reference title",
            },
        }
        for index in range(1, 6)
    ]


def generated_result(principal="I50.9", secondaries=(), procedures=()):
    return {
        "model": "glm-5.3", "finish_reason": "stop",
        "parsed": {
            "principal_diagnosis": {"code": principal},
            "secondary_diagnoses": [{"code": code} for code in secondaries],
            "procedures": [{"code": code} for code in procedures],
            "uncertain_codes": [{"code": "E43"}],
        },
        "raw_response": "synthetic", "usage": {},
    }


class PilotTests(unittest.TestCase):
    def test_paid_budget_is_five_and_resume_never_repeats_failures(self):
        samples = synthetic_samples()
        calls = []

        def call(record):
            # Only model-visible fields reach the generator.
            self.assertEqual(set(record), {"input"})
            calls.append(record)
            if len(calls) == 2:
                raise RuntimeError("Do not log this synthetic sensitive exception body")
            return generated_result()

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print") as log:
                generate_five(samples, run_dir, call)
                generate_five(samples, run_dir, call)
            attempts, outcomes = read_events(run_dir)
            self.assertEqual(len(calls), 5)
            self.assertEqual(len(attempts), 5)
            self.assertEqual(len(outcomes), 5)
            self.assertEqual(outcomes["synthetic-2"]["error_type"], "RuntimeError")
            self.assertNotIn("sensitive exception", str(log.call_args_list))
            self.assertNotIn("sensitive exception", (run_dir / "generation_events.jsonl").read_text())

    def test_reserved_interrupted_request_is_not_repeated(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            (run_dir / "generation_events.jsonl").write_text(
                json.dumps({"event": "request_reserved", "sample_id": "synthetic-1"}) + "\n"
            )
            calls = []
            with patch("builtins.print"):
                outcomes = generate_five(synthetic_samples(), run_dir, lambda record: calls.append(record) or generated_result())
            self.assertEqual(len(calls), 4)
            self.assertNotIn("synthetic-1", outcomes)

    def test_adapter_deduplicates_excludes_uncertain_and_never_uses_reference_codes(self):
        samples = synthetic_samples()
        outcomes = {
            "synthetic-1": {"result": generated_result("I50.9", ["N17.9", "I509", "N179"], ["5A1D70Z", "5A1D70Z"])},
            "synthetic-2": {"result": {**generated_result(), "parsed": None}},
            "synthetic-3": {"result": {**generated_result(), "finish_reason": "length"}},
            "synthetic-4": {"error_type": "APIError"},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "claims.tsv"
            states = prepare_generated_claims(samples, outcomes, path)
            with path.open(newline="") as handle:
                rows = list(csv.DictReader(handle, delimiter="\t"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["principal_dx"], "I509")
            self.assertEqual(rows[0]["secondary_dxes"], "N179")
            self.assertEqual(rows[0]["procedures"], "5A1D70Z")
            self.assertEqual(states["synthetic-2"], "invalid_response_schema")
            self.assertEqual(states["synthetic-3"], "incomplete_response")
            self.assertEqual(states["synthetic-4"], "request_failed")
            self.assertEqual(states["synthetic-5"], "request_interrupted_or_not_run")

    def test_manifest_prevents_changing_prompt_or_sample_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            bind_run(run_dir, synthetic_samples(), "glm-5.3", "unchanged base prompt")
            bind_run(run_dir, synthetic_samples(), "glm-5.3", "unchanged base prompt")
            with self.assertRaises(ValueError):
                bind_run(run_dir, synthetic_samples(), "glm-5.3", "different prompt")

    def test_env_loader_treats_values_as_literals_and_preserves_exported_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text('OTHER_KEY=ignored\nexport LUMEN_API_KEY="synthetic-$(not-executed)"\n')
            with patch.dict(os.environ, {}, clear=True):
                load_api_key(path)
                self.assertEqual(os.environ["LUMEN_API_KEY"], "synthetic-$(not-executed)")
                os.environ["LUMEN_API_KEY"] = "synthetic-exported"
                load_api_key(path)
                self.assertEqual(os.environ["LUMEN_API_KEY"], "synthetic-exported")
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError):
                    load_api_key(Path(directory) / "absent")

    def test_private_directory_rejects_repository_output_and_symlink_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            derived = root / "derived"
            derived.mkdir()
            self.assertEqual(require_private_directory(derived / "run", derived), (derived / "run").resolve())
            with self.assertRaises(ValueError):
                require_private_directory(root / "repo", derived)
            try:
                (derived / "escape").symlink_to(root, target_is_directory=True)
            except OSError:
                # Windows allows symlinks only with Developer Mode or administrator rights.
                self.skipTest("cannot create symlinks on this system")
            with self.assertRaises(ValueError):
                require_private_directory(derived / "escape" / "run", derived)

    def test_sample_join_rejects_mismatched_admission_before_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            samples = synthetic_samples()
            inputs = root / "inputs.jsonl"
            refs = root / "references.jsonl"
            inputs.write_text("".join(json.dumps(sample["input_record"]) + "\n" for sample in samples))
            refs.write_text("".join(json.dumps(sample["reference"]) + "\n" for sample in samples))
            self.assertEqual(len(load_five_samples(inputs, refs)), 5)
            samples[0]["reference"]["hadm_id"] = "different-synthetic-admission"
            refs.write_text("".join(json.dumps(sample["reference"]) + "\n" for sample in samples))
            with self.assertRaises(ValueError):
                load_five_samples(inputs, refs)


@unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
class CmsIntegrationTests(unittest.TestCase):
    def test_generated_codes_group_and_compare_against_recorded_drg(self):
        samples = synthetic_samples()
        samples[2]["reference"]["observed_ms_drg"] = "291"
        secondaries = [[], ["N179"], ["E43"], [], []]
        outcomes = {
            f"synthetic-{index}": {
                "result": generated_result("BADCODE" if index == 5 else "I509", secondaries[index - 1])
            }
            for index in range(1, 6)
        }
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory) / "private"
            run_dir.mkdir()
            claims = run_dir / "claims.tsv"
            output = run_dir / "grouped.tsv"
            states = prepare_generated_claims(samples, outcomes, claims)
            libraries = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
            classes = run_dir / "classes"
            compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes, libraries)
            run_grouper(classes, libraries, claims, output)
            rows, summary = compare_drgs(samples, states, output)
            self.assertEqual([row["llm_ms_drg"] for row in rows[:4]], ["293", "292", "291", "293"])
            self.assertEqual(summary["grouped_ok"], 4)
            self.assertEqual(summary["exact_matches"], 3)
            self.assertEqual(summary["different_drgs"], 1)
            self.assertEqual(summary["not_comparable"], 1)
            self.assertEqual(rows[-1]["status"], "INVALID_PDX")
            summary["request_attempts"] = 5
            results_dir = Path(directory) / "aggregate"
            write_reports(run_dir, results_dir, rows, summary)
            aggregate = (results_dir / "summary.json").read_text() + (results_dir / "README.md").read_text()
            self.assertNotIn("synthetic-", aggregate)
            self.assertNotIn("hadm_id", aggregate)
            self.assertNotIn("Synthetic clinical text", aggregate)


if __name__ == "__main__":
    unittest.main()
