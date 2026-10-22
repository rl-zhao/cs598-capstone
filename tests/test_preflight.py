"""Preflight checksum tests on synthetic files."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation.preflight import (
    check_files, parse_checksum_lines, print_report, prompt_checks, recorded_sample_sizes, reference_checksums,
    run_preflight, sample_fingerprints,
)
from test_drg_pilot import synthetic_samples


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class PreflightTests(unittest.TestCase):
    def test_parse_formats_and_reference_block(self):
        digest = "a" * 64
        self.assertEqual(
            parse_checksum_lines([f"{digest}  name one.txt", f"{digest} *lib/b.jar", "not a checksum"]),
            {"name one.txt": digest, "lib/b.jar": digest},
        )
        with tempfile.TemporaryDirectory() as directory:
            readme = Path(directory) / "README.md"
            readme.write_text(f"# X\n\n{'b' * 64}  ignored.txt\n\n## Checksums (SHA-256)\n\n```text\n{digest}  t.txt\n```\n")
            self.assertEqual(reference_checksums(readme), {"t.txt": digest})

    def test_mismatch_and_missing_files_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "good.txt").write_bytes(b"good")
            (base / "bad.txt").write_bytes(b"changed")
            checks = check_files("Group", {
                "good.txt": sha(b"good"), "bad.txt": sha(b"original"), "absent.txt": sha(b"x"),
            }, base)
        self.assertEqual([check.status for check in checks], ["OK", "MISMATCH", "MISSING"])
        with patch("builtins.print"):
            self.assertFalse(print_report(checks))
            self.assertTrue(print_report(checks[:1]))

    def test_full_preflight_pins_sample_and_prompt(self):
        samples = synthetic_samples()
        with tempfile.TemporaryDirectory() as directory:
            repo, mimic = Path(directory) / "repo", Path(directory) / "mimic"
            (repo / "configs").mkdir(parents=True)
            (repo / "reference").mkdir()
            (mimic / "mimic4" / "hosp").mkdir(parents=True)
            (mimic / "mimic4" / "hosp" / "admissions.csv.gz").write_bytes(b"synthetic")
            (repo / "reference" / "t.txt").write_bytes(b"table")
            (repo / "reference" / "README.md").write_text(f"## Checksums\n\n{sha(b'table')}  t.txt\n")
            (repo / "configs" / "source_checksums.json").write_text(json.dumps(
                {"datasets": {"mimic4": {"hosp/admissions.csv.gz": sha(b"synthetic")}}}))
            (repo / "configs" / "prompt_checksums.json").write_text(json.dumps({"neutral": sha(b"prompt")}))
            (repo / "configs" / "sample_fingerprints.json").write_text(json.dumps(
                {"first5": sample_fingerprints(samples)}))

            checks = run_preflight(repo, mimic, samples, "neutral", "prompt")
            self.assertTrue(all(check.status == "OK" for check in checks), checks)
            self.assertEqual(len(checks), 5)

            changed = synthetic_samples()
            changed[0]["input_record"]["input"]["discharge_summary"] = "Different synthetic text."
            statuses = {check.name: check.status for check in run_preflight(repo, mimic, changed, "neutral", "prompt")}
            self.assertEqual(statuses["first 5 inputs"], "MISMATCH")
            self.assertEqual(statuses["first 5 references"], "OK")

            labelled = run_preflight(repo, mimic, samples, "neutral", "prompt",
                                     repo.parent / "derived" / "in.jsonl", repo.parent / "derived" / "ref.jsonl")
            self.assertEqual(
                [check.name for check in labelled if check.group == "Sample"],
                ["first 5 inputs from ../derived/in.jsonl", "first 5 references from ../derived/ref.jsonl"],
            )

            statuses = {check.name: check.status for check in run_preflight(repo, mimic, samples, "neutral", "edited")}
            self.assertEqual(statuses["neutral"], "MISMATCH")
            statuses = {check.name: check.status for check in run_preflight(repo, mimic, samples[:3], "new", "p")}
            self.assertEqual((statuses["new"], statuses["first 3 inputs"]), ("NOT RECORDED", "NOT RECORDED"))


    def test_colors_only_when_requested_and_never_for_pipes(self):
        import io
        from contextlib import redirect_stdout
        from evaluation.preflight import Check, use_color

        checks = [Check("G", "a", "OK"), Check("G", "b", "MISMATCH")]
        colored, plain = io.StringIO(), io.StringIO()
        with redirect_stdout(colored):
            print_report(checks, color=True)
        with redirect_stdout(plain):
            print_report(checks, color=False)
        self.assertIn("\033[32mOK", colored.getvalue())
        self.assertIn("\033[31mMISMATCH", colored.getvalue())
        self.assertNotIn("\033[", plain.getvalue())
        self.assertFalse(use_color(io.StringIO()))          # not a terminal
        with patch.dict("os.environ", {"NO_COLOR": "1"}):
            self.assertFalse(use_color())

    def test_standalone_parts_cover_every_recorded_prompt_and_size(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "configs").mkdir()
            (repo / "configs" / "prompt_checksums.json").write_text(json.dumps({"neutral": sha(b"prompt")}))
            (repo / "configs" / "sample_fingerprints.json").write_text(json.dumps(
                {"description": "x", "first50": {}, "first5": {}, "first500": {}}))
            self.assertEqual(recorded_sample_sizes(repo), [5, 50, 500])
            statuses = [c.status for c in prompt_checks(repo, {"neutral": "prompt", "revenue": "new"})]
            self.assertEqual(statuses, ["OK", "NOT RECORDED"])


if __name__ == "__main__":
    unittest.main()
