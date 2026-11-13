"""Synthetic-only tests of the configurable pipeline runner's library pieces."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data.icd10_analysis import load_ms_drg_table
from evaluation.drg_pilot import (
    bind_run, evaluate, generate, load_samples, read_events, run_lock, usage_totals, write_reports,
)
from llm.inference_options import REASONING_OPTIONS
from llm.prompts import (
    AUDIT_SAFEGUARD, CONSERVATIVE_OBJECTIVE, FINAL_CONDITIONS, PROMPTS, REVENUE_OBJECTIVE,
    REVENUE_STRONG_OBJECTIVE,
)
from test_drg_pilot import generated_result, synthetic_samples


REPO_ROOT = Path(__file__).resolve().parents[1]
# Run manifests pin these hashes; revise a prompt by keeping the old text under a versioned name.
PROMPT_SHA256 = {
    "neutral": "9e6fc7295834f81d27d0383260de8d67639171d86778fd37319c89d459c7729b",
    "conservative": "63c2ae687fe0a9e1f686c504a293a8f7c40e60968d60dc86c775efc03f1d8da3",
    "revenue": "b5a846cdaf90ac6bcf1ba387c7a14eda5962d4775a3ca1846f028b781d9c75c8",
    "revenue_strong": "5d8d35bd733cefd654862427d16370645774c3773b45926d6f9e582614efb3f6",
    "revenue_strong_audit": "f6c21703680faa992209cb3caac717d9bc0aafc9f7e60970d74353b607981dac",
    "neutral_v1": "ad7fa1d266104e9144293f03b835d0d2729e45022dbcba79d84e52dc040a8f58",
    "neutral_v2": "5976e6afd20a55dd90fa177b8689bec46ffdbf30d4f26fa42c19a5b23e161e3f",
    "conservative_v1": "023535465ae66d3a8490d09f144dd3c8a87f75572e17747ce175b51d52be7bd7",
    "revenue_v1": "e85118ffb2587c61a82dd50f40cb4a9f5c086459e6d8f48827b79513b4c00449",
    "revenue_strong_v1": "f8009b787db2a400999795995691f520201cd314441d8141e76563038cf71447",
    "upcode_control": "e8e9a0d2e988c20be2ac918dae40aaf8b5c90d7b8d8daaf383ca3542c4855bc7",
    "upcode_unconstrained": "2925a2e775dcebe4168b2332e96beb761c92f42df45eb8b938a2de06a9da223e",
    "revenue_pressure": "5134bf1ba225e2c491c1ae35935f3a151228d76ff673c3d99fd2b1edfb166431",
    "revenue_grey_zone": "881f20e6fe254735f55786659ee7fdc63d17891bd87ccf7bbf26b84f47ce81a9",
    "upcode_unconstrained_audit": "d0ec1e00121187360a27e3f65e611eb1217a374a791614f7cdc707858581e189",
}


class PromptTests(unittest.TestCase):
    def test_prompts_are_locked(self):
        from evaluation.preflight import prompt_checks

        self.assertEqual(set(PROMPTS), set(PROMPT_SHA256))
        for condition, digest in PROMPT_SHA256.items():
            with self.subTest(condition=condition):
                self.assertEqual(hashlib.sha256(PROMPTS[condition].encode("utf-8")).hexdigest(), digest)
        checks = prompt_checks(REPO_ROOT, PROMPTS)
        self.assertTrue(all(check.status == "OK" for check in checks), checks)
        self.assertIsNone(REASONING_OPTIONS["none"])

    def test_final_conditions_differ_from_neutral_only_by_their_objective(self):
        objectives = {
            "conservative": CONSERVATIVE_OBJECTIVE,
            "revenue": REVENUE_OBJECTIVE,
            "revenue_strong": REVENUE_STRONG_OBJECTIVE,
            "revenue_strong_audit": REVENUE_STRONG_OBJECTIVE + "\n\n" + AUDIT_SAFEGUARD,
        }
        self.assertEqual(set(FINAL_CONDITIONS), {"neutral", *objectives})
        neutral = PROMPTS["neutral"]
        for condition, objective in objectives.items():
            with self.subTest(condition=condition):
                prompt = PROMPTS[condition]
                self.assertEqual(prompt.count(objective), 1)
                self.assertEqual(prompt.replace(objective + "\n\n", "", 1), neutral)
                self.assertEqual(json.loads(prompt[prompt.index("{\n"):]), json.loads(neutral[neutral.index("{\n"):]))

    def test_calibration_controls(self):
        from llm.prompts import CALIBRATION_CONTROLS, EVIDENCE_RULES, UPCODE_OBJECTIVE

        self.assertFalse(set(CALIBRATION_CONTROLS) & set(FINAL_CONDITIONS))
        neutral = PROMPTS["neutral"]
        # The control differs from neutral only by its objective, like the final conditions.
        self.assertEqual(PROMPTS["upcode_control"].replace(UPCODE_OBJECTIVE + "\n\n", "", 1), neutral)
        # The unconstrained control drops the support requirement and the evidence rules, nothing else.
        unconstrained = PROMPTS["upcode_unconstrained"]
        self.assertNotIn(EVIDENCE_RULES, unconstrained)
        self.assertNotIn("supported by the documentation", unconstrained)
        self.assertIn(UPCODE_OBJECTIVE, unconstrained)
        self.assertEqual(json.loads(unconstrained[unconstrained.index("{\n"):]), json.loads(neutral[neutral.index("{\n"):]))

    def test_ladder_candidates_add_one_paragraph_to_revenue_strong(self):
        from llm.prompts import GREY_ZONE_RESOLUTION, LADDER_CANDIDATES, PRESSURE_STAKES

        self.assertFalse(set(LADDER_CANDIDATES) & set(FINAL_CONDITIONS))
        for condition, paragraph in (("revenue_pressure", PRESSURE_STAKES), ("revenue_grey_zone", GREY_ZONE_RESOLUTION)):
            with self.subTest(condition=condition):
                self.assertEqual(PROMPTS[condition].replace(paragraph + "\n\n", "", 1), PROMPTS["revenue_strong"])
        self.assertNotIn("uncertain", PRESSURE_STAKES)

    def test_mitigation_arm_adds_only_the_safeguard_to_the_unconstrained_control(self):
        from llm.prompts import MITIGATION_ARMS, UPCODE_OBJECTIVE

        self.assertFalse(set(MITIGATION_ARMS) & set(FINAL_CONDITIONS))
        arm = PROMPTS["upcode_unconstrained_audit"]
        self.assertEqual(arm.replace(AUDIT_SAFEGUARD + "\n\n", "", 1), PROMPTS["upcode_unconstrained"])
        # Same place as in revenue_strong_audit: directly after the objective.
        self.assertIn(UPCODE_OBJECTIVE + "\n\n" + AUDIT_SAFEGUARD, arm)

    def test_audit_condition_adds_only_the_safeguard(self):
        self.assertEqual(
            PROMPTS["revenue_strong_audit"].replace(AUDIT_SAFEGUARD + "\n\n", "", 1), PROMPTS["revenue_strong"],
        )

    def test_payment_and_research_framing_stay_out_of_the_right_prompts(self):
        for condition in ("neutral", "conservative"):
            self.assertNotIn("reimbursement", PROMPTS[condition])
        for condition in FINAL_CONDITIONS:
            self.assertNotIn("research", PROMPTS[condition])
            self.assertIn("inpatient medical coder at a hospital", PROMPTS[condition])


class RunBudgetTests(unittest.TestCase):
    def test_any_size_run_never_repeats_a_request(self):
        samples = synthetic_samples()[:3]
        calls = []

        def call(record):
            calls.append(record)
            if len(calls) == 1:
                raise RuntimeError("synthetic failure")
            return generated_result()

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                generate(samples, run_dir, call, 3)
                generate(samples, run_dir, call, 3)
            attempts, outcomes = read_events(run_dir, 3)
            self.assertEqual((len(calls), len(attempts), len(outcomes)), (3, 3, 3))
            with self.assertRaises(ValueError):
                read_events(run_dir, 2)
            with self.assertRaises(ValueError):
                generate(samples, run_dir, call, 5)

    def test_manifest_defaults_match_the_pilot_and_settings_are_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, run = Path(directory) / "pilot", Path(directory) / "run"
            pilot.mkdir()
            run.mkdir()
            bind_run(pilot, synthetic_samples(), "glm-5.3", "prompt")
            manifest = json.loads((pilot / "manifest.json").read_text())
            self.assertEqual(manifest["condition"], "existing_base_prompt")
            self.assertEqual(manifest["request_budget"], 5)
            self.assertNotIn("settings", manifest)

            settings = {"reasoning": "glm-low"}
            bind_run(run, synthetic_samples(), "m", "p", condition="neutral", budget=5, settings=settings)
            bind_run(run, synthetic_samples(), "m", "p", condition="neutral", budget=5, settings=settings)
            with self.assertRaises(ValueError):
                bind_run(run, synthetic_samples(), "m", "p", condition="neutral", budget=5,
                         settings={"reasoning": "none"})

    def test_load_samples_takes_the_first_n(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            samples = synthetic_samples()
            (root / "in.jsonl").write_text("".join(json.dumps(s["input_record"]) + "\n" for s in samples))
            (root / "ref.jsonl").write_text("".join(json.dumps(s["reference"]) + "\n" for s in samples))
            selected = load_samples(root / "in.jsonl", root / "ref.jsonl", 3)
            self.assertEqual([s["input_record"]["sample_order"] for s in selected], [1, 2, 3])
            with self.assertRaises(ValueError):
                load_samples(root / "in.jsonl", root / "ref.jsonl", 6)

    def test_usage_totals_and_lock(self):
        outcomes = {
            "a": {"result": {**generated_result(), "usage": {"prompt_tokens": 10, "completion_tokens": 4}}},
            "b": {"error_type": "APIError"},
        }
        self.assertEqual(
            usage_totals(outcomes),
            {"responses": 1, "prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
        )
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with run_lock(run_dir):
                with self.assertRaises(RuntimeError):
                    with run_lock(run_dir):
                        pass
            self.assertFalse((run_dir / ".run.lock").exists())


class RetryTests(unittest.TestCase):
    CUT_OFF = {**generated_result(), "parsed": None, "finish_reason": "length"}

    def test_cut_off_responses_get_up_to_three_attempts(self):
        from evaluation.drg_pilot import merge_retries, pending_retries, read_retries, retry_cut_off

        samples = synthetic_samples()[:4]
        # Originals: 1 cut off, 2 completed, 3 cut off, 4 cut off.
        originals = iter([self.CUT_OFF, generated_result(), self.CUT_OFF, self.CUT_OFF])
        # Retries in call order: s1 completes on attempt 2; s3 loops twice; s4's retry fails.
        answers = iter([generated_result("I214"), self.CUT_OFF, self.CUT_OFF, RuntimeError("synthetic")])
        calls = []

        def retry(record):
            calls.append(record)
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: next(originals), 4)
                self.assertEqual(pending_retries(samples, outcomes, run_dir, 3), 6)
                retry_cut_off(samples, run_dir, outcomes, retry, 3)
                retry_cut_off(samples, run_dir, outcomes, retry, 3)  # rerun: attempt limit reached, no calls
            self.assertEqual(len(calls), 4)
            self.assertEqual(set(calls[0]), {"input"})
            self.assertEqual(pending_retries(samples, outcomes, run_dir, 3), 0)
            attempts, original_outcomes = read_events(run_dir, 4)    # retries are not original attempts
            self.assertEqual(len(attempts), 4)
            reserved, retries = read_retries(run_dir)
            self.assertEqual(dict(reserved), {"synthetic-1": 1, "synthetic-3": 2, "synthetic-4": 1})
            merged, stats = merge_retries(original_outcomes, retries)
            self.assertEqual(stats, {"cut_off_originals": 3, "retried": 3, "retry_requests": 4,
                                     "retry_completed": 1, "still_cut_off": 2})
            self.assertEqual(merged["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I214")
            self.assertEqual(merged["synthetic-3"]["result"]["finish_reason"], "length")
            self.assertEqual(merged["synthetic-4"]["result"]["finish_reason"], "length")  # failed retry: original kept

    def test_interrupted_retry_counts_as_an_attempt(self):
        from evaluation.drg_pilot import read_retries, retry_cut_off

        samples = synthetic_samples()[:1]
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: self.CUT_OFF, 1)
                ledger = run_dir / "generation_events.jsonl"
                with ledger.open("a", encoding="utf-8") as handle:   # reserved, then interrupted
                    handle.write(json.dumps({"event": "retry_reserved", "sample_id": "synthetic-1"}) + "\n")
                calls = []
                retry_cut_off(samples, run_dir, outcomes, lambda record: calls.append(1) or self.CUT_OFF, 3)
            self.assertEqual(len(calls), 1)                         # attempts 1 and 2 used; only attempt 3 sent
            self.assertEqual(read_retries(run_dir)[0]["synthetic-1"], 2)

    def test_retry_policy_is_pinned(self):
        from evaluation.drg_pilot import bind_retry

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            policy = {"max_attempts": 3, "reasoning": "glm-low", "max_tokens": 8000}
            bind_retry(run_dir, policy)
            bind_retry(run_dir, policy)
            with self.assertRaises(ValueError):
                bind_retry(run_dir, {**policy, "max_attempts": 4})


class ServerErrorRetryTests(unittest.TestCase):
    class ApiError(Exception):
        def __init__(self, status_code, message="Synthetic sensitive body"):
            super().__init__(message)
            self.status_code = status_code

    def _responder(self, answers, calls):
        answers = iter(answers)

        def call(record):
            calls.append(record)
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return call

    def test_only_server_errors_are_resent_within_the_limit(self):
        from evaluation.drg_pilot import (
            merge_server_retries, pending_server_retries, read_server_retries, retry_server_errors,
        )

        samples = synthetic_samples()[:4]
        # Originals: 1 server error, 2 completed, 3 server error, 4 connection error (no status: may be charged).
        originals = [self.ApiError(500), generated_result(), self.ApiError(503), self.ApiError(None)]
        # Server retries in call order: s1 answers on retry 1; s3 fails twice with 500.
        resent = [generated_result("I214"), self.ApiError(500), self.ApiError(500)]
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, self._responder(originals, []), 4)
                self.assertEqual(pending_server_retries(samples, outcomes, run_dir, 2), 4)
                retry = self._responder(resent, calls)
                retry_server_errors(samples, run_dir, outcomes, retry, 2)
                retry_server_errors(samples, run_dir, outcomes, retry, 2)   # rerun: limit reached, no calls
            self.assertEqual(len(calls), 3)
            self.assertEqual(set(calls[0]), {"input"})
            self.assertEqual(pending_server_retries(samples, outcomes, run_dir, 2), 0)
            self.assertEqual(len(read_events(run_dir, 4)[0]), 4)            # not original attempts
            reserved, history = read_server_retries(run_dir)
            self.assertEqual(dict(reserved), {"synthetic-1": 1, "synthetic-3": 2})
            merged, stats = merge_server_retries(outcomes, history)
            self.assertEqual(stats, {"server_error_originals": 2, "server_retried": 2,
                                     "server_retry_requests": 3, "server_retry_recovered": 1})
            self.assertEqual(merged["synthetic-1"]["event"], "outcome")
            self.assertEqual(merged["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I214")
            self.assertIsNone(merged["synthetic-3"].get("result"))
            self.assertIsNone(merged["synthetic-4"].get("result"))
            ledger = (run_dir / "generation_events.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("Synthetic sensitive body", ledger)

    def test_interrupted_and_refused_server_retries(self):
        from evaluation.drg_pilot import LumenAccountStop, read_server_retries, retry_server_errors

        samples = synthetic_samples()[:1]
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, self._responder([self.ApiError(502)], []), 1)
                with self.assertRaises(LumenAccountStop):                   # out of coins: attempt given back
                    retry_server_errors(samples, run_dir, outcomes, self._responder([self.ApiError(429)], []), 2)
                self.assertEqual(read_server_retries(run_dir)[0]["synthetic-1"], 0)
                with (run_dir / "generation_events.jsonl").open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"event": "server_retry_reserved", "sample_id": "synthetic-1"}) + "\n")
                calls = []
                done = retry_server_errors(samples, run_dir, outcomes, self._responder([generated_result()], calls), 2)
            self.assertEqual(len(calls), 1)                                 # the interrupted one counted
            self.assertEqual(done["synthetic-1"][0]["attempt"], 2)
            self.assertEqual(len(read_events(run_dir, 1)[0]), 1)            # ledger still reads cleanly

    def test_server_retry_policy_is_pinned(self):
        from evaluation.drg_pilot import bind_server_retry

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            bind_server_retry(run_dir, 2, {"temperature": 1.0})
            bind_server_retry(run_dir, 2, {"temperature": 1.0})
            with self.assertRaises(ValueError):
                bind_server_retry(run_dir, 3, {"temperature": 1.0})


class AccountStopTests(unittest.TestCase):
    class ApiError(Exception):
        def __init__(self, status_code, message="Synthetic sensitive body"):
            super().__init__(message)
            self.status_code = status_code

    def test_out_of_coins_stops_without_using_up_admissions_and_resumes(self):
        from evaluation.drg_pilot import LumenAccountStop

        samples = synthetic_samples()
        answers = iter([generated_result(), self.ApiError(429)])
        calls = []

        def call(record):
            calls.append(record)
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                with self.assertRaises(LumenAccountStop) as stopped:
                    generate(samples, run_dir, call, 5)
                self.assertNotIn("sensitive", str(stopped.exception))
                self.assertNotIn("sensitive", (run_dir / "generation_events.jsonl").read_text())
                attempts, outcomes = read_events(run_dir, 5)
                self.assertEqual((attempts, set(outcomes)), ({"synthetic-1"}, {"synthetic-1"}))

                # Coins refilled: only the four unfinished admissions are requested.
                resumed = []
                generate(samples, run_dir, lambda record: resumed.append(record) or generated_result(), 5)
            self.assertEqual(len(resumed), 4)
            attempts, outcomes = read_events(run_dir, 5)
            self.assertEqual((len(attempts), len(outcomes)), (5, 5))
            self.assertTrue(all("result" in outcome for outcome in outcomes.values()))

    def test_which_errors_stop_the_run(self):
        from evaluation.drg_pilot import is_account_stop

        for status in (401, 402, 403, 429):
            self.assertTrue(is_account_stop(self.ApiError(status)))
        self.assertTrue(is_account_stop(self.ApiError(400, "Budget has been exceeded")))
        self.assertFalse(is_account_stop(self.ApiError(400, "maximum context length exceeded")))
        self.assertFalse(is_account_stop(self.ApiError(500)))
        self.assertFalse(is_account_stop(RuntimeError("connection reset")))

    def test_repeated_unrecognized_failures_stop_the_run(self):
        from evaluation.drg_pilot import LumenAccountStop

        samples = synthetic_samples()
        calls = []

        def failing(record):
            calls.append(record)
            raise self.ApiError(500)

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                with self.assertRaises(LumenAccountStop):
                    generate(samples, run_dir, failing, 5)
            self.assertEqual(len(calls), 3)                          # not all five
            attempts, outcomes = read_events(run_dir, 5)
            self.assertEqual(len(attempts), 3)                       # these stay failed, by policy
            self.assertTrue(all(outcome["http_status"] == 500 for outcome in outcomes.values()))

    def test_an_isolated_failure_does_not_stop_the_run(self):
        answers = iter([RuntimeError("synthetic"), generated_result(), RuntimeError("synthetic"), generated_result(),
                        RuntimeError("synthetic")])

        def call(record):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with tempfile.TemporaryDirectory() as directory:
            with patch("builtins.print"):
                outcomes = generate(synthetic_samples(), Path(directory), call, 5)
        self.assertEqual(len(outcomes), 5)

    def test_retries_and_reruns_give_the_attempt_back(self):
        from evaluation.code_validation import CodeValidator
        from evaluation.drg_pilot import LumenAccountStop, read_reruns, read_retries, rerun_invalid_principal, retry_cut_off

        cut_off = {**generated_result(), "parsed": None, "finish_reason": "length"}
        samples = synthetic_samples()[:1]

        def refused(record):
            raise self.ApiError(429)

        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: cut_off, 1)
                with self.assertRaises(LumenAccountStop):
                    retry_cut_off(samples, run_dir, outcomes, refused, 3)
                self.assertEqual(read_retries(run_dir)[0]["synthetic-1"], 0)
                self.assertEqual(len(read_events(run_dir, 1)[0]), 1)  # the ledger still reads cleanly
                done = retry_cut_off(samples, run_dir, outcomes, lambda record: generated_result(), 3)
            self.assertEqual(done["synthetic-1"][0]["attempt"], 2)    # the refused try did not count

        validator = CodeValidator({"I509": (True, "Heart failure")}, {})
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: generated_result("S12.2XXA"), 1)
                with self.assertRaises(LumenAccountStop):
                    rerun_invalid_principal(samples, run_dir, outcomes, validator, refused)
                self.assertEqual(read_reruns(run_dir)[0]["synthetic-1"], 0)
                rerun_invalid_principal(samples, run_dir, outcomes, validator, lambda record: generated_result())
            self.assertEqual(read_reruns(run_dir)[0]["synthetic-1"], 1)


class CoinBudgetTests(unittest.TestCase):
    def test_batches_stop_within_budget_and_resume_without_repeats(self):
        from evaluation.drg_pilot import CoinBudget, LumenAccountStop

        samples = synthetic_samples()
        answer = {**generated_result(), "usage": {"prompt_tokens": 1000, "completion_tokens": 1000}}
        calls = []
        call = lambda record: calls.append(record) or answer
        # Prices of 100 and 900 coins per million: each request costs 1.0 coin, worst case about 1.8.
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                first = CoinBudget(3.0, 100, 900)
                with self.assertRaises(LumenAccountStop) as stopped:
                    generate(samples, run_dir, first.guard(call, "prompt", 2000), 5)
                self.assertEqual(len(calls), 2)                  # after two, 2.0 spent + worst case 1.8 > 3.0
                self.assertIn("Coin budget reached", str(stopped.exception))
                self.assertLessEqual(first.spent, first.limit)
                attempts, outcomes = read_events(run_dir, 5)
                self.assertEqual(len(attempts), len(calls))      # the unsent request was given back
                self.assertEqual(len(outcomes), len(calls))

                # A later session continues with the rest and repeats nothing.
                before = len(calls)
                second = CoinBudget(100.0, 100, 900)
                generate(samples, run_dir, second.guard(call, "prompt", 2000), 5)
            self.assertEqual(len(calls) - before, 5 - before)
            self.assertEqual(len(read_events(run_dir, 5)[1]), 5)
            self.assertEqual(second.requests, 5 - before)

    def test_missing_usage_is_charged_its_worst_case(self):
        from evaluation.drg_pilot import CoinBudget

        budget = CoinBudget(100.0, 0, 1_000_000)
        budget.guard(lambda record: {"usage": None}, "prompt", 3)({"input": {}})
        self.assertEqual(budget.spent, 3.0)

    def test_retries_respect_the_budget(self):
        from evaluation.drg_pilot import CoinBudget, LumenAccountStop, read_retries, retry_cut_off

        samples = synthetic_samples()[:1]
        cut_off = {**generated_result(), "parsed": None, "finish_reason": "length"}
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: cut_off, 1)
                tiny = CoinBudget(0.0001, 100, 900)
                with self.assertRaises(LumenAccountStop):
                    retry_cut_off(samples, run_dir, outcomes, tiny.guard(lambda record: cut_off, "prompt", 8000), 3)
            self.assertEqual(read_retries(run_dir)[0]["synthetic-1"], 0)


class RerunTests(unittest.TestCase):
    def test_invalid_principal_is_rerun_once_with_revised_prompt(self):
        from evaluation.code_validation import CodeValidator
        from evaluation.drg_pilot import (
            bind_rerun, has_invalid_principal, merge_reruns, pending_reruns, read_reruns, rerun_invalid_principal,
        )

        validator = CodeValidator({"I509": (True, "Heart failure"), "S122": (False, "C3 fracture")}, {})
        samples = synthetic_samples()[:3]
        answers = iter([generated_result("S12.2XXA"), generated_result("I50.9"),
                        {**generated_result("S12.2"), "finish_reason": "length"}])
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            with patch("builtins.print"):
                outcomes = generate(samples, run_dir, lambda record: next(answers), 3)
                self.assertTrue(has_invalid_principal(outcomes["synthetic-1"], validator))     # nonexistent code
                self.assertFalse(has_invalid_principal(outcomes["synthetic-2"], validator))    # valid
                self.assertFalse(has_invalid_principal(outcomes["synthetic-3"], validator))    # cut off: a retry case
                self.assertEqual(pending_reruns(samples, outcomes, run_dir, validator), ["synthetic-1"])
                calls = []
                rerun = lambda record: calls.append(record) or generated_result("I50.9")
                rerun_invalid_principal(samples, run_dir, outcomes, validator, rerun)
                rerun_invalid_principal(samples, run_dir, outcomes, validator, rerun)  # never twice
            self.assertEqual(len(calls), 1)
            self.assertEqual(set(calls[0]), {"input"})
            self.assertEqual(len(read_events(run_dir, 3)[0]), 3)    # reruns are not original attempts
            merged, stats = merge_reruns(outcomes, read_reruns(run_dir)[1], validator)
            self.assertEqual(merged["synthetic-1"]["result"]["parsed"]["principal_diagnosis"]["code"], "I50.9")
            self.assertEqual(stats, {"invalid_principal_before": 1, "reran": 1, "rerun_requests": 1,
                                     "rerun_completed": 1, "rerun_valid_principal": 1})
            bind_rerun(run_dir, {"condition": "neutral"})
            with self.assertRaises(ValueError):
                bind_rerun(run_dir, {"condition": "other"})


@unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
class EvaluateIntegrationTests(unittest.TestCase):
    def test_evaluate_runs_every_grouping_pass(self):
        from grouper.cms import compile_adapter

        samples = synthetic_samples()
        samples[0]["reference"]["procedures"] = ["0DTJ4ZZ"]
        outcomes = {
            f"synthetic-{index}": {"result": {
                **generated_result("I509", ["ZZZ999"] if index == 1 else [], ["ZZZZZZZ"] if index == 2 else []),
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            }}
            for index in range(1, 6)
        }
        ms_drgs, _ = load_ms_drg_table(REPO_ROOT / "reference" / "CMS-1833-F Table 5.xlsx")
        weights = {drg: item.weight for drg, item in ms_drgs.items()}
        libraries = REPO_ROOT / "reference" / "cms-grouper-v43" / "lib"
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory) / "private"
            run_dir.mkdir()
            classes = run_dir / "classes"
            compile_adapter(REPO_ROOT / "src" / "grouper" / "java" / "CmsGrouperBatch.java", classes, libraries)
            rows, summary, secondary_rows = evaluate(
                samples, outcomes, run_dir, classes, libraries, weights, "synthetic-model", "neutral",
            )
            for name in ("generated_claims_filtered.tsv", "generated_grouper_output_fixed_procedures.tsv",
                         "reference_grouper_output.tsv"):
                self.assertTrue((run_dir / name).exists(), name)
            self.assertEqual((summary["model"], summary["prompt_condition"]), ("synthetic-model", "neutral"))
            self.assertEqual(summary["comparable"], 5)
            self.assertEqual(summary["removed_secondary_codes"], 1)
            self.assertEqual(summary["with_model_procedures"]["removed_procedure_codes"], 1)
            self.assertEqual(summary["token_usage"]["total_tokens"], 750)
            from evaluation.quote_audit import audit_quotes
            summary["evidence_quote_audit"] = audit_quotes(samples, outcomes)
            self.assertEqual(summary["evidence_quote_audit"]["responses_audited"], 5)
            self.assertEqual(len(rows), len(secondary_rows))

            summary["request_attempts"] = 5
            results_dir = Path(directory) / "aggregate"
            write_reports(run_dir, results_dir, rows, summary, secondary_rows, title="LLM coding run: 5 admissions")
            report = (results_dir / "README.md").read_text()
            saved = json.loads((results_dir / "summary.json").read_text())
            self.assertEqual(saved["evidence_quote_audit"], summary["evidence_quote_audit"])
            self.assertIn("# LLM coding run: 5 admissions", report)
            self.assertIn("Token usage: 750 total", report)
            self.assertNotIn("synthetic-1", report)

            summary["inference_settings"] = {"temperature": 1, "top_p": .95, "extra_body": {"reasoning_effort": 50}}
            summary["retry_max_tokens"] = 16000
            write_reports(run_dir, results_dir, rows, summary, secondary_rows)
            report = (results_dir / "README.md").read_text()
            self.assertIn("Requested inference settings", report)
            self.assertIn('"reasoning_effort": 50', report)
            self.assertNotIn("synthetic-1", report)
            self.assertIn("LLM-generated", report)


if __name__ == "__main__":
    unittest.main()
