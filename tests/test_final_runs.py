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

    def all_runs(self):
        return [run for section in ("people", "optional") for runs in self.plan.get(section, {}).values() for run in runs]

    def test_every_assignment_is_runnable(self):
        for section in ("people", "optional"):
            for person, runs in self.plan.get(section, {}).items():
                for key, condition in runs:
                    with self.subTest(person=person, run=(key, condition)):
                        self.assertIn(person, self.plan["people"])
                        self.assertIn(key, self.plan["models"])
                        self.assertIn(condition, PROMPTS)
                        self.assertIn(self.plan["models"][key]["model"], self.prices)

    def test_no_run_is_assigned_twice(self):
        names = [final_runs.run_name(key, c, self.plan["limit"]) for key, c in self.all_runs()]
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

    def test_optional_runs_come_after_core_runs(self):
        plan = {"people": {"a": [["m", "neutral"]]}, "optional": {"a": [["x", "neutral"]]}}
        self.assertEqual(final_runs.assignments(plan, "a"), [("m", "neutral", False), ("x", "neutral", True)])
        self.assertEqual(final_runs.assignments(plan, "a", include_optional=False), [("m", "neutral", False)])
        self.assertEqual(final_runs.assignments({"people": {"a": []}}, "a"), [])

    def test_every_model_resolves_through_the_runner(self):
        plan = dict(self.plan, limit=5)
        for key in plan["models"]:
            with self.subTest(model=key):
                manifests = final_runs.expected_manifests(plan, key, "neutral", [])
                self.assertEqual(manifests["manifest.json"]["model"], plan["models"][key]["model"])
                self.assertEqual(manifests["server_retry_manifest.json"]["max_server_retries"], 2)
                self.assertEqual(manifests["transport_retry_manifest.json"]["max_transport_retries"], 1)
        beam = final_runs.expected_manifests(plan, "beam", "neutral", [])["manifest.json"]["settings"]
        self.assertEqual((beam["temperature"], beam["top_p"], beam["max_tokens"]), (0.7, 0.99, 32768))

    def test_each_model_runs_the_same_prompts(self):
        # A model's conditions are compared with each other, so every model in the plan needs the same set.
        conditions = {}
        for key, condition in self.all_runs():
            conditions.setdefault(key, set()).add(condition)
        self.assertEqual(len({frozenset(c) for c in conditions.values()}), 1, conditions)

    def test_requests_wait_for_the_lock(self):
        self.assertFalse(final_runs.is_locked({"status": "PROVISIONAL 2026-11-13: ..."}))
        self.assertTrue(final_runs.is_locked({"status": "LOCKED 2026-11-14"}))

    def test_java_version_is_read_from_both_version_styles(self):
        from unittest import mock

        outputs = {
            "openjdk version \"17.0.9\" 2023-10-17\nOpenJDK Runtime": 17,
            "javac 25.0.1": 25,
            "java version \"1.8.0_381\"": 8,
        }
        for text, major in outputs.items():
            done = mock.Mock(stdout="", stderr=text)
            with mock.patch.object(final_runs.subprocess, "run", return_value=done):
                self.assertEqual(final_runs._java_major("java"), major, text)
        with mock.patch.object(final_runs.subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(final_runs._java_major("javac"))

    def test_run_names_split_into_model_and_prompt(self):
        self.assertEqual(final_runs.short_name("final_ds41_1017_upcode_unconstrained_audit_first500"),
                         ("ds41_1017", "upcode_unconstrained_audit"))
        self.assertEqual(final_runs.short_name("final_glm53_neutral_first500"), ("glm53", "neutral"))

    def test_both_tables_render_every_run(self):
        row = {"run": "final_glm53_neutral_first500", "state": "in progress", "originals": 7, "answered": 6,
               "failed": 0, "sending": 1, "interrupted": 0, "cut_off_now": 0, "cut_off_retries": 0,
               "server_retries": 1, "lost_retries": 0, "principal_retries": 0, "coins": 0.1}
        done = dict(row, run="final_beam_neutral_first500", state="done", originals=500, sending=0)
        plain = final_runs.render_table("a", [row, done], "Paused: test.", 500, [0.02, 0.01], [False, True])
        self.assertIn("final_glm53_neutral_first500", plain)
        self.assertIn("final_beam_neutral_first500 (optional)", plain)
        try:
            from rich.console import Console
        except ImportError:
            self.skipTest("rich is not installed")
        console = Console(width=200, record=True, color_system=None)
        console.print(final_runs.render_rich("a", [row, done], "Paused: test.", 500, [0.02, 0.01], [False, True]))
        text = console.export_text()
        for expected in ("glm53", "beam (opt)", "sending", "done", "7/500", "0/1/0/0", "Paused: test.",
                         "7/500 admissions, 0/1 runs done"):
            self.assertIn(expected, text)

    def test_principal_retry_template_names_the_source_run(self):
        template = final_runs.run_name("glm53", "{condition}", 500)
        self.assertEqual(template.format(condition="neutral"), final_runs.run_name("glm53", "neutral", 500))


if __name__ == "__main__":
    unittest.main()
