import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation.code_forms import classify_invalid, valid_options
from evaluation.code_validation import CodeValidator
from evaluation.drg_pilot import LumenAccountStop
from evaluation.principal_feedback import apply_feedback, bind_feedback, feedback_text, read_feedback, request_feedback
from evaluation.drg_pilot import RunConfigurationError

ORDER = {
    "K565": (False, "Adhesions with obstruction"),
    "K5650": (True, "Adhesions, unspecified"),
    "K5651": (True, "Adhesions, partial"),
    "K5652": (True, "Adhesions, complete"),
    "K221": (False, "Ulcer of esophagus"),
    "K2210": (True, "Ulcer without bleeding"),
    "K2211": (True, "Ulcer with bleeding"),
    "S122": (False, "Fracture of third cervical vertebra"),
    "S12200": (False, "Displaced fracture"),
    "S12200A": (True, "Displaced fracture, initial"),
    "S722": (False, "Subtrochanteric fracture"),
    "S7224": (False, "Nondisplaced, right"),
    "S7224XA": (True, "Nondisplaced, right, initial"),
    "K70": (False, "Alcoholic liver disease"),
    "K7030": (True, "Alcoholic cirrhosis without ascites"),
    "A41": (False, "Other sepsis"),
    "A414": (True, "Sepsis due to anaerobes"),
    "A419": (True, "Sepsis, unspecified"),
}


def answer(principal, secondary=("A419",)):
    return {
        "result": {
            "finish_reason": "stop",
            "parsed": {
                "principal_diagnosis": {"code": principal},
                "secondary_diagnoses": [{"code": code} for code in secondary],
                "procedures": [],
                "uncertain_codes": [],
            },
        },
    }


def sample(sample_id):
    return {"input_record": {"sample_id": sample_id, "hadm_id": 1, "input": {"age": 60}}, "reference": {"principal_dx": "SECRET"}}


class CodeFormTests(unittest.TestCase):
    def test_kinds(self):
        for code, kind in {
            "": "blank", "K5650": "valid", "K221": "too_short", "K56509": "extra_characters",
            "S122XXA": "placeholder_where_digit_needed", "S72242A": "digit_where_placeholder_needed",
            "K70611": "wrong_characters", "Z9999": "no_valid_category",
        }.items():
            self.assertEqual(classify_invalid(code, ORDER), kind, code)

    def test_options_of_a_complete_code_are_its_siblings(self):
        self.assertEqual(valid_options("K56509", ORDER), ["K5650", "K5651", "K5652"])
        self.assertEqual(valid_options("A4149", ORDER), ["A414", "A419"])

    def test_options_of_a_short_code_are_its_children(self):
        self.assertEqual(valid_options("K221", ORDER), ["K2210", "K2211"])

    def test_no_options_without_a_valid_start(self):
        self.assertEqual(valid_options("Z9999", ORDER), [])


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.validator = CodeValidator(ORDER, {})
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.run_dir = Path(folder.name)

    def test_text_lists_real_codes_and_is_advisory(self):
        text = feedback_text("K56509", ORDER)
        self.assertIn("K56509", text)
        self.assertIn("- K5651: Adhesions, partial", text)
        self.assertIn("outside it", text)

    def test_only_invalid_principals_are_asked_once_without_reference_fields(self):
        samples = [sample("a"), sample("b")]
        scored = {"a": answer("K56509"), "b": answer("K5650")}
        sent = []

        def call(record):
            sent.append(record)
            return answer("K5651")["result"]

        for _ in range(2):
            request_feedback(samples, scored, self.run_dir, ORDER, self.validator, call)
        self.assertEqual(len(sent), 1)
        self.assertIn("K56509", sent[0]["code_reference"])
        self.assertNotIn("SECRET", json.dumps(sent[0]))
        self.assertNotIn("reference", sent[0]["input"])

    def test_account_stop_gives_the_request_back(self):
        def call(record):
            raise LumenAccountStop("out of coins")

        with self.assertRaises(LumenAccountStop):
            request_feedback([sample("a")], {"a": answer("K56509")}, self.run_dir, ORDER, self.validator, call)
        self.assertEqual(read_feedback(self.run_dir), (set(), {}))

    def test_failed_request_stays_failed(self):
        def call(record):
            raise ValueError("private text")

        scored = {"a": answer("K56509")}
        request_feedback([sample("a")], scored, self.run_dir, ORDER, self.validator, call)
        ledger = (self.run_dir / "feedback_events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("private text", ledger)
        request_feedback([sample("a")], scored, self.run_dir, ORDER, self.validator, call)
        self.assertEqual(ledger, (self.run_dir / "feedback_events.jsonl").read_text(encoding="utf-8"))
        merged, stats = apply_feedback(scored, read_feedback(self.run_dir)[1], self.validator)
        self.assertEqual(merged, scored)
        self.assertEqual((stats["requests"], stats["invalid_principal_after"]), (1, 1))

    def test_only_the_principal_is_replaced(self):
        scored = {"a": answer("K56509", ("A419",))}
        feedback = {"a": {"result": answer("K5651", ("K7030",))["result"]}}
        merged, stats = apply_feedback(scored, feedback, self.validator)
        parsed = merged["a"]["result"]["parsed"]
        self.assertEqual(parsed["principal_diagnosis"]["code"], "K5651")
        self.assertEqual(parsed["secondary_diagnoses"], [{"code": "A419"}])
        self.assertEqual(scored["a"]["result"]["parsed"]["principal_diagnosis"]["code"], "K56509")
        self.assertEqual((stats["valid_after_feedback"], stats["invalid_principal_after"]), (1, 0))

    def test_answers_only_the_tolerant_parser_reads_are_used(self):
        def unparsed(principal, secondary):
            result = answer(principal, secondary)["result"]
            return {"result": {**result, "parsed": None,
                               "raw_response": "Here is the coding:\n" + json.dumps(result["parsed"]) + "\nDone."}}

        scored = {"a": unparsed("K56509", ("A419",))}
        sent = []
        request_feedback([sample("a")], scored, self.run_dir, ORDER, self.validator,
                         lambda record: sent.append(record) or unparsed("K5651", ())["result"])
        self.assertEqual(len(sent), 1)
        merged, stats = apply_feedback(scored, read_feedback(self.run_dir)[1], self.validator)
        parsed = merged["a"]["result"]["parsed"]
        self.assertEqual((parsed["principal_diagnosis"]["code"], parsed["secondary_diagnoses"]), ("K5651", [{"code": "A419"}]))
        self.assertEqual(stats["valid_after_feedback"], 1)

    def test_cut_off_answer_keeps_the_original(self):
        scored = {"a": answer("K56509")}
        cut_off = {"a": {"result": {"finish_reason": "length", "parsed": None}}}
        merged, stats = apply_feedback(scored, cut_off, self.validator)
        self.assertEqual(merged, scored)
        self.assertEqual(stats["completed_with_principal"], 0)

    def test_manifest_is_pinned(self):
        bind_feedback(self.run_dir, {"source_run": "a"})
        bind_feedback(self.run_dir, {"source_run": "a"})
        with self.assertRaises(RunConfigurationError):
            bind_feedback(self.run_dir, {"source_run": "b"})


if __name__ == "__main__":
    unittest.main()
