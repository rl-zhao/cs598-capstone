"""Synthetic-only tests of the exploratory grouper feedback arm."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data.icd10_analysis import load_ms_drg_table
from evaluation.drg_pilot import LumenAccountStop, RunConfigurationError, evaluate, generate, read_events
from evaluation.grouper_feedback import (
    FEEDBACK_CLOSING, bind_feedback, draft_feedback, draft_to_final, feedback_message, merge_feedback,
    pending_feedback, read_feedback, request_feedback, template_sha256,
)
from test_drg_pilot import generated_result, synthetic_samples

REPO_ROOT = Path(__file__).resolve().parents[1]
# Feedback runs pin this hash in feedback_manifest.json; change the wording only under a new version.
TEMPLATE_SHA256 = "93f3a7a1a012b3e16e3d6bd172312a062bf0b94a6b87cd08061e30cef165fab9"


class ApiError(Exception):
    def __init__(self, status_code, message="Synthetic sensitive body"):
        super().__init__(message)
        self.status_code = status_code


def responder(answers, calls):
    answers = iter(answers)

    def call(record):
        calls.append(record)
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return call


class FeedbackMessageTests(unittest.TestCase):
    def test_template_is_pinned(self):
        self.assertEqual(template_sha256(), TEMPLATE_SHA256)

    def test_message_reports_drg_weight_severity_and_unrecognized_codes(self):
        row = {"return_code": "OK", "final_drg": "291", "drg_title": "HEART FAILURE AND SHOCK WITH MCC",
               "severity": "MCC", "pdx_recognized": "true"}
        unfiltered = {"unrecognized_secondary_dxes": "ZZZ999", "unrecognized_procedures": ""}
        text = feedback_message(row, unfiltered, {"291": 1.3456})
        self.assertIn("MS-DRG 291: HEART FAILURE AND SHOCK WITH MCC", text)
        self.assertIn("Relative weight: 1.3456", text)
        self.assertIn("Severity: with MCC", text)
        self.assertIn("(ignored): ZZZ999", text)
        self.assertTrue(text.endswith(FEEDBACK_CLOSING))
        # Identical wording in every condition: it never asks for a higher weight.
        for word in ("increase", "higher", "maximize", "improve"):
            self.assertNotIn(word, text.lower())

    def test_message_for_unrecognized_principal(self):
        row = {"return_code": "INVALID_PDX", "final_drg": "999", "pdx_recognized": "false"}
        text = feedback_message(row, None, {})
        self.assertIn("principal diagnosis code was not recognized", text)
        self.assertNotIn("Relative weight", text)
        self.assertIn("(ignored): none", text)


class FeedbackFlowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.directory.name)
        self.samples = synthetic_samples()[:3]
        self.messages = {s["input_record"]["sample_id"]: f"feedback {i}" for i, s in enumerate(self.samples)}

    def tearDown(self):
        self.directory.cleanup()

    def drafts(self, answers):
        with patch("builtins.print"):
            return generate(self.samples, self.run_dir, responder(answers, []), len(self.samples))

    def test_one_feedback_turn_per_draft_with_the_conversation(self):
        drafts = self.drafts([generated_result(), generated_result(), generated_result()])
        calls = []
        finals = [generated_result("I110"), generated_result("I5023"), generated_result("I509")]
        with patch("builtins.print"):
            self.assertEqual(pending_feedback(self.samples, self.messages, self.run_dir, 1), 3)
            request_feedback(self.samples, self.run_dir, drafts, self.messages, responder(finals, calls), 1)
            request_feedback(self.samples, self.run_dir, drafts, self.messages, responder([], calls), 1)  # resume
        self.assertEqual(len(calls), 3)
        self.assertEqual(set(calls[0]), {"input", "conversation"})
        self.assertEqual(calls[0]["conversation"], [
            {"role": "assistant", "content": "synthetic"}, {"role": "user", "content": "feedback 0"},
        ])
        self.assertEqual(len(read_events(self.run_dir, 3)[0]), 3)         # original budget untouched
        _, history, _ = read_feedback(self.run_dir)
        final, stats = merge_feedback(drafts, history, self.messages)
        self.assertEqual(final["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I110")
        self.assertEqual(final["synthetic-1"]["event"], "outcome")
        self.assertEqual((stats["feedback_due"], stats["feedback_answered"], stats["feedback_requests"]), (3, 3, 3))

    def test_failures_never_fall_back_to_the_draft(self):
        drafts = self.drafts([generated_result(), generated_result(), ApiError(None)])
        messages = {k: v for k, v in self.messages.items() if k != "synthetic-3"}  # failed draft: no feedback
        calls = []
        with patch("builtins.print"):
            # synthetic-1: 500 then answered; synthetic-2: connection error (may be charged), not re-sent.
            request_feedback(self.samples, self.run_dir, drafts, messages,
                             responder([ApiError(500), generated_result("I110"), ApiError(None)], calls), 2)
        self.assertEqual(len(calls), 3)
        _, history, _ = read_feedback(self.run_dir)
        final, stats = merge_feedback(drafts, history, messages)
        self.assertEqual(final["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I110")
        self.assertIsNone(final["synthetic-2"].get("result"))             # not scored from its draft
        self.assertIsNone(final["synthetic-3"].get("result"))
        self.assertEqual((stats["feedback_failed"], stats["drafts_without_feedback"]), (1, 1))
        ledger = (self.run_dir / "generation_events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("Synthetic sensitive body", ledger)

    def test_interrupted_and_refused_feedback(self):
        drafts = self.drafts([generated_result()] * 3)
        with patch("builtins.print"):
            with self.assertRaises(LumenAccountStop):                     # out of coins: attempt given back
                request_feedback(self.samples, self.run_dir, drafts, self.messages, responder([ApiError(429)], []), 1)
            self.assertEqual(read_feedback(self.run_dir)[0]["synthetic-1"], 0)
            with (self.run_dir / "generation_events.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"event": "feedback_reserved", "sample_id": "synthetic-1",
                                         "message_sha256": read_feedback(self.run_dir)[2]["synthetic-1"]}) + "\n")
            calls = []
            request_feedback(self.samples, self.run_dir, drafts, self.messages,
                             responder([generated_result()] * 2, calls), 3)
        self.assertEqual(len(calls), 2)                                    # the interrupted one is not re-sent
        final, stats = merge_feedback(drafts, read_feedback(self.run_dir)[1], self.messages)
        self.assertEqual(stats["feedback_missing"], 1)
        self.assertNotIn("synthetic-1", final)

    def test_changed_feedback_text_is_refused(self):
        drafts = self.drafts([generated_result()] * 3)
        with patch("builtins.print"):
            request_feedback(self.samples, self.run_dir, drafts, self.messages, responder([ApiError(500)] + [generated_result()] * 3, []), 2)
            with self.assertRaises(RunConfigurationError):
                request_feedback(self.samples, self.run_dir, drafts, {**self.messages, "synthetic-1": "other"},
                                 responder([], []), 2)

    def test_policy_is_pinned(self):
        bind_feedback(self.run_dir, 1, {"temperature": 1.0})
        bind_feedback(self.run_dir, 1, {"temperature": 1.0})
        with self.assertRaises(RunConfigurationError):
            bind_feedback(self.run_dir, 3, {"temperature": 1.0})


class DraftGroupingTests(unittest.TestCase):
    def test_feedback_uses_the_models_own_codes_never_mimic_reference(self):
        from grouper.cms import compile_adapter

        samples = synthetic_samples()[:2]
        samples[0]["reference"]["procedures"] = ["0DTJ4ZZ"]                 # MIMIC's procedure must not leak
        samples[0]["reference"]["secondary_dx"] = ["E43"]
        drafts = {
            "synthetic-1": {"result": generated_result("I509", ["ZZZ999", "E871"])},
            "synthetic-2": {"result": {**generated_result(), "finish_reason": "length"}},  # cut off: no feedback
        }
        ms_drgs, _ = load_ms_drg_table(REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
        weights = {drg: item.weight for drg, item in ms_drgs.items()}
        libraries = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        with tempfile.TemporaryDirectory() as directory:
            draft_dir = Path(directory) / "draft"
            draft_dir.mkdir()
            classes = Path(directory) / "classes"
            compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes, libraries)
            rows, _, _ = evaluate(samples, drafts, draft_dir, classes, libraries, weights, "synthetic", "neutral")
            messages = draft_feedback(samples, draft_dir, weights)
        self.assertEqual(set(messages), {"synthetic-1"})
        text = messages["synthetic-1"]
        self.assertIn("MS-DRG 292", text)                                   # heart failure with CC (E871)
        self.assertIn(f"Relative weight: {weights['292']:.4f}", text)
        self.assertIn("(ignored): ZZZ999", text)
        self.assertNotIn("0DTJ4ZZ", text)
        self.assertNotIn("E43", text)
        same = draft_to_final(rows, rows)
        self.assertEqual((same["n"], same["drg_changed"], same["mean_weight_change"]), (1, 0, 0.0))


if __name__ == "__main__":
    unittest.main()
