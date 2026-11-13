import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from llm.prompts import PROMPTS  # noqa: E402
import final_runs  # noqa: E402


class FinalRunPlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((REPO_ROOT / "configs" / "final_runs.json").read_text(encoding="utf-8"))
        self.prices = json.loads((REPO_ROOT / "configs" / "model_prices.json").read_text(encoding="utf-8"))["models"]

    def test_every_assignment_is_runnable(self):
        for person, runs in self.plan["people"].items():
            for key, condition in runs:
                with self.subTest(person=person, run=(key, condition)):
                    self.assertIn(key, self.plan["models"])
                    self.assertIn(condition, PROMPTS)
                    self.assertIn(self.plan["models"][key]["model"], self.prices)

    def test_no_run_is_assigned_twice(self):
        names = [final_runs.run_name(key, c, self.plan["limit"]) for runs in self.plan["people"].values() for key, c in runs]
        self.assertEqual(len(names), len(set(names)))

    def test_conditions_of_one_model_share_settings(self):
        # Paired comparisons need identical settings; they come from the model entry, never the assignment.
        for model in self.plan["models"].values():
            self.assertNotIn("--prompt", model["flags"])
            self.assertNotIn("--run-name", model["flags"])
            self.assertNotIn("--max-coins", model["flags"])

    def test_differences_catch_changed_missing_and_extra_settings(self):
        expected = {"model": "m", "settings": {"temperature": 1.0, "top_p": 0.95}}
        self.assertEqual(final_runs.differences(expected, expected), [])
        changed = {"model": "m", "settings": {"temperature": 0.7, "top_p": 0.95, "top_k": 20}}
        self.assertEqual(final_runs.differences(expected, changed), [
            "settings.temperature: expected 1.0, found 0.7", "settings.top_k: not in the plan",
        ])
        self.assertEqual(final_runs.differences(expected, {"settings": expected["settings"]}),
                         ["model: expected 'm', found None"])

    def test_expected_settings_come_from_the_runner_itself(self):
        plan = dict(self.plan, limit=5)
        manifests = final_runs.expected_manifests(plan, "glm53", "neutral", [])
        settings = manifests["manifest.json"]["settings"]
        self.assertEqual(settings["temperature"], 1.0)
        self.assertEqual(settings["max_tokens"], 16000)
        self.assertEqual(settings["extra_body"]["reasoning_effort"], "low")  # glm-low, via --reasoning auto
        self.assertEqual(manifests["server_retry_manifest.json"]["max_server_retries"], 2)

    def test_principal_retry_template_names_the_source_run(self):
        template = final_runs.run_name("glm53", "{condition}", 500)
        self.assertEqual(template.format(condition="neutral"), final_runs.run_name("glm53", "neutral", 500))


if __name__ == "__main__":
    unittest.main()
