"""Harness tests on a small synthetic code set; no Lumen, GPU or MIMIC data."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation.drg_pilot import generate
from evaluation.preflight import harness_checks
from harness.code_tree import REFERENCE_HEADER, CodeTree, compress_seventh, estimate_tokens, select_within_budget
from harness.selectors import KeywordSelector, chunk_tokens, group_question, highest_across_chunks
from harness.store import fingerprint, load_harness, pin, write_harness
from test_drg_pilot import generated_result, synthetic_samples


REPO_ROOT = Path(__file__).resolve().parents[1]
ENTRIES = {
    "I50": (False, "Heart failure"),
    "I5033": (True, "Acute on chronic diastolic heart failure"),
    "I509": (True, "Heart failure, unspecified"),
    "N17": (False, "Acute kidney failure"),
    "N179": (True, "Acute kidney failure, unspecified"),
    "S72": (False, "Fracture of femur"),
    "S72001A": (True, "Fracture of right femur, initial encounter for closed fracture"),
    "S72001D": (True, "Fracture of right femur, subsequent encounter"),
    "S72001S": (True, "Fracture of right femur, sequela"),
    "S72002A": (True, "Fracture of left femur, initial encounter for closed fracture"),
    "S72002D": (True, "Fracture of left femur, subsequent encounter"),
}


def tree():
    return CodeTree(dict(ENTRIES))


class CodeTreeTests(unittest.TestCase):
    def test_keeps_one_seventh_character_variant(self):
        self.assertEqual(
            compress_seventh(["S72001A", "S72001D", "S72001S", "I509", "O30001", "O30002"]),
            ["I509", "O30001", "O30002", "S72001A"],
        )

    def test_large_groups_split_and_small_ones_do_not(self):
        leaves = tree().leaf_groups(max_group_tokens=25)
        self.assertIn("N17", leaves)
        self.assertNotIn("S72", leaves)
        self.assertEqual(sorted(code for codes in leaves.values() for code in codes),
                         ["I5033", "I509", "N179", "S72001A", "S72002A"])

    def test_render_is_in_code_order_and_says_the_list_is_advisory(self):
        text = tree().render(["N17", "I50"])
        self.assertTrue(text.startswith(REFERENCE_HEADER))
        self.assertIn("you may report a valid code that is not listed", text)
        self.assertLess(text.index("I50.33"), text.index("N17.9"))
        self.assertEqual(text, tree().render(["I50", "N17", "I50"]))

    def test_budget_takes_best_groups_that_fit(self):
        code_tree = tree()
        leaves = code_tree.leaf_groups(1000)
        chosen = select_within_budget({"S72": 9.0, "N17": 5.0, "I50": 0.0}, leaves, code_tree, 10_000)
        self.assertEqual(chosen, ["S72", "N17"])                       # zero scores are never included
        budget = estimate_tokens(REFERENCE_HEADER) + estimate_tokens(code_tree.line("N179"))
        tight = select_within_budget({"S72": 9.0, "N17": 5.0}, leaves, code_tree, budget)
        self.assertEqual(tight, ["N17"])                               # S72 does not fit


class SelectorTests(unittest.TestCase):
    def test_keyword_selector_matches_note_language(self):
        selector = KeywordSelector(tree(), 10_000)
        chosen = selector.scores("Admitted with diastolic heart failure exacerbation.")
        self.assertGreater(chosen["I50"], chosen["N17"])               # "failure" alone also matches N17
        self.assertNotIn("S72", chosen)
        self.assertEqual(selector.select("Nothing relevant here."), [])

    def test_scoring_uses_diagnosis_sections_not_labs_or_instructions(self):
        from harness.selectors import diagnosis_sections

        note = "Discharge Diagnosis:\nheart failure\n\nDischarge Instructions:\nfracture precautions\n"
        kept = diagnosis_sections(note)
        self.assertIn("heart failure", kept)
        self.assertNotIn("fracture", kept)
        self.assertEqual(diagnosis_sections("No headers at all."), "No headers at all.")

    def test_note_chunks_overlap_and_cover_the_note(self):
        tokens = list(range(10))
        self.assertEqual(chunk_tokens(tokens, 20, 2), [tokens])
        chunks = chunk_tokens(tokens, 4, 1)
        self.assertEqual(chunks[0], [0, 1, 2, 3])
        self.assertEqual(chunks[1][0], 3)
        self.assertEqual(chunks[-1][-1], 9)

    def test_group_score_is_highest_across_chunks(self):
        predictions = {"first": [0.9, 0.1], "second": [0.2, 0.7]}
        best = highest_across_chunks(["first", "second"], ["I50", "N17"], lambda chunk, _: predictions[chunk])
        self.assertEqual(best, {"I50": 0.9, "N17": 0.7})

    def test_medjev_question_shape(self):
        question = group_question(tree(), "I50")
        self.assertEqual(question["type"], "noul")
        self.assertIn("Heart failure", question["instructions"])
        self.assertEqual(set(question["criteria"]), {"true", "false"})


class StoreAndPreflightTests(unittest.TestCase):
    def build(self, root, name="h1", selections=None, sample_inputs="sample-fp"):
        selections = selections or {"synthetic-1": ["I50"], "synthetic-2": ["N17"]}
        return write_harness(root / "harness" / name, name, selections, tree(), sample_inputs, "keyword", {})

    def test_reloaded_harness_matches_and_any_change_changes_the_fingerprint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            built = self.build(root)
            loaded = load_harness(root / "harness" / "h1", tree())
            self.assertEqual(loaded.fingerprint, built.fingerprint)
            self.assertEqual(loaded.references["synthetic-1"], tree().render(["I50"]))
            self.assertNotEqual(fingerprint("other-sample", built.references), built.fingerprint)
            changed = self.build(root, "h2", {"synthetic-1": ["S72"], "synthetic-2": ["N17"]})
            self.assertNotEqual(changed.fingerprint, built.fingerprint)

    def test_preflight_catches_missing_changed_and_wrong_sample(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "configs").mkdir()
            (root / "reference").mkdir()
            order = "\n".join(
                f"{i:05d} {code:<7} {int(billable)} {description[:60]:<60} {description}"
                for i, (code, (billable, description)) in enumerate(ENTRIES.items(), 1)
            ) + "\n"
            (root / "reference" / "icd10cm_order_2026.txt").write_text(order, encoding="utf-8")
            code_tree = CodeTree.from_order_file(root / "reference" / "icd10cm_order_2026.txt")
            selections = root / "harness" / "h1"
            built = write_harness(selections, "h1", {"synthetic-1": ["I50"]}, code_tree, "sample-fp", "keyword", {})
            pin(root, built, 1, "keyword")
            statuses = lambda current: [
                check.status for check in harness_checks(root, root / "harness", ["h1"], lambda n: current)
            ]
            self.assertEqual(statuses("sample-fp"), ["OK", "OK"])
            self.assertEqual(statuses("different-sample"), ["OK", "MISMATCH"])

            (selections / "selections.jsonl").write_text(
                json.dumps({"sample_id": "synthetic-1", "groups": ["N17"]}) + "\n", encoding="utf-8",
            )
            self.assertEqual(statuses("sample-fp")[0], "MISMATCH")
            self.assertEqual(statuses("sample-fp")[1], "OK")

            missing = harness_checks(root, root / "harness", ["not-received"], lambda n: "x")
            self.assertEqual([check.status for check in missing], ["MISSING"])
            self.assertFalse(missing[0].passed)


class ModelInputTests(unittest.TestCase):
    def test_harness_reaches_the_model_only_when_attached(self):
        samples = synthetic_samples()[:2]
        samples[0]["code_reference"] = "Reference text"
        seen = []
        with tempfile.TemporaryDirectory() as directory:
            with patch("builtins.print"):
                generate(samples, Path(directory), lambda record: seen.append(record) or generated_result(), 2)
        self.assertEqual(set(seen[0]), {"input", "code_reference"})
        self.assertEqual(set(seen[1]), {"input"})                      # no harness: same as before

    def test_user_message_without_a_harness_is_unchanged(self):
        import importlib.util
        if importlib.util.find_spec("openai") is None:
            self.skipTest("openai not installed")
        from llm.lumen_client import build_clinical_prompt

        record = {"input": {"age": 70, "discharge_summary": "Text."}}
        without = build_clinical_prompt(record)
        self.assertEqual(
            without, 'Analyze the following inpatient clinical record.\n\n' + json.dumps(record["input"], indent=2),
        )
        self.assertEqual(build_clinical_prompt({**record, "code_reference": "List"}), without + "\n\nList")


if __name__ == "__main__":
    unittest.main()
