"""Synthetic tests of the model-answer parser and offline re-parsing."""

import json
import unittest

from llm.response_parsing import parse_json_response, parsed_answer, recovered_by_parser

ANSWER = {"principal_diagnosis": {"code": "I5023"}, "secondary_diagnoses": [{"code": "E871"}]}
TEXT = json.dumps(ANSWER, indent=2)


def old_parser(text):
    """The parser before the tolerant fallback, kept here to pin backward compatibility."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:].lstrip()
    return json.loads(text)


class StrictPathTests(unittest.TestCase):
    def test_everything_the_old_parser_read_is_read_identically(self):
        for text in (TEXT, f"  {TEXT}\n", f"```json\n{TEXT}\n```", f"```\n{TEXT}\n```", "[1, 2]", '"text"'):
            self.assertEqual(parse_json_response(text), old_parser(text))


class TolerantPathTests(unittest.TestCase):
    def test_one_object_with_extra_text(self):
        for text in (f"{TEXT}\n\nNote: codes reflect documentation.", f"{TEXT}\n{{",
                     f"Here is the coding:\n{TEXT}", f"Coding below.\n```json\n{TEXT}\n```\nDone.",
                     f"```json\n{TEXT}\n```\n```"):
            with self.subTest(text=text[-30:]):
                self.assertEqual(parse_json_response(text), ANSWER)

    def test_a_repeated_identical_object_is_accepted(self):
        self.assertEqual(parse_json_response(f"{TEXT}\n{TEXT}"), ANSWER)

    def test_two_different_codings_are_refused(self):
        other = json.dumps({**ANSWER, "principal_diagnosis": {"code": "I110"}})
        with self.assertRaises(json.JSONDecodeError):
            parse_json_response(f"{TEXT}\nRevised:\n{other}")

    def test_the_coding_object_wins_over_other_objects(self):
        self.assertEqual(parse_json_response(f'{{"note": "draft"}}\n{TEXT}'), ANSWER)

    def test_invalid_json_is_never_repaired(self):
        # The truncated answer still holds complete nested objects; they must not be taken for the answer.
        for text in ('{"principal_diagnosis": {"code": "I5023"},}', TEXT[:-5], "", "no json here",
                     'Sorry.\n{"code": "I5023"}'):
            with self.assertRaises(json.JSONDecodeError):
                parse_json_response(text)


class ReparseTests(unittest.TestCase):
    def test_saved_results_are_reparsed_from_raw_text(self):
        saved = {"raw_response": f"{TEXT}\nThanks.", "parsed": None, "finish_reason": "stop"}
        self.assertEqual(parsed_answer(saved), ANSWER)
        self.assertTrue(recovered_by_parser(saved))
        strict = {"raw_response": TEXT, "parsed": ANSWER}
        self.assertEqual(parsed_answer(strict), ANSWER)
        self.assertFalse(recovered_by_parser(strict))
        self.assertIsNone(parsed_answer({"raw_response": "not json", "parsed": None}))
        self.assertEqual(parsed_answer({"parsed": ANSWER}), ANSWER)          # no raw text kept
        self.assertIsNone(parsed_answer(None))


if __name__ == "__main__":
    unittest.main()
