import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation.preflight import recorded_sample_sizes, sample_key

REPO_ROOT = Path(__file__).resolve().parents[1]


class SampleSetTests(unittest.TestCase):
    def test_main_sample_keeps_its_keys(self):
        self.assertEqual(sample_key(50), "first50")
        self.assertEqual(sample_key(50, Path("data/derived/llm_eval/llm_inputs.jsonl")), "first50")

    def test_other_sample_sets_are_keyed_by_folder(self):
        self.assertEqual(sample_key(50, Path("data/derived/llm_eval/val_pilot/llm_inputs.jsonl")), "val_pilot/first50")

    def test_standalone_preflight_sizes_ignore_other_sample_sets(self):
        self.assertEqual(recorded_sample_sizes(REPO_ROOT), [5, 50, 500])


if __name__ == "__main__":
    unittest.main()
