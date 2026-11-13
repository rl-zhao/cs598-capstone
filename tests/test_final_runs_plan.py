import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from llm import prompts  # noqa: E402

PLAN = REPO_ROOT / "docs" / "final_runs_plan.md"


class FinalRunsPlanTests(unittest.TestCase):
    """The plan quotes prompt text; it must stay identical to what is run."""

    def test_every_quoted_block_is_prompt_text(self):
        blocks = re.findall(r"```text\n(.*?)\n```", PLAN.read_text(encoding="utf-8"), re.DOTALL)
        sections = [prompts.TASK, prompts.EVIDENCE_RULES, prompts.CODE_FORMAT_RULE, prompts.REVENUE_STRONG_OBJECTIVE,
                    prompts.PRESSURE_STAKES, prompts.GREY_ZONE_RESOLUTION, prompts.UPCODE_OBJECTIVE,
                    prompts.AUDIT_SAFEGUARD]
        self.assertEqual(len(blocks), len(sections))
        for block in blocks:
            with self.subTest(block=block[:40]):
                self.assertIn(block, sections)

    def test_every_ladder_prompt_is_named(self):
        text = PLAN.read_text(encoding="utf-8")
        for condition in ("neutral", "revenue_strong", "revenue_pressure", "revenue_grey_zone",
                          "upcode_control", "upcode_unconstrained", "upcode_unconstrained_audit"):
            self.assertIn(f"`{condition}`", text)
            self.assertIn(condition, prompts.PROMPTS)


if __name__ == "__main__":
    unittest.main()
