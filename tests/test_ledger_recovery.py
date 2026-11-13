"""Ledger behaviour after a crash, a power loss or Ctrl+C. Synthetic samples only."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation.drg_pilot import (  # noqa: E402
    generate, lock_owner, merge_resends, pending_server_retries, process_alive, run_lock, pending_transport_retries, read_events, read_transport_retries,
    retry_cut_off, retry_server_errors, retry_transport_failures,
)

SAMPLES = [{"input_record": {"sample_id": f"s{i}", "input": {"text": "synthetic"}}} for i in range(3)]


def answer(_record):
    return {"content": "{}", "finish_reason": "stop"}


class LedgerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.tmp.name)
        self.ledger = self.run_dir / "generation_events.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def events(self):
        return [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]

    def test_ctrl_c_releases_the_request_so_the_next_run_sends_it_again(self):
        calls = []

        def interrupted(record):
            calls.append(record)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return answer(record)

        with self.assertRaises(KeyboardInterrupt):
            generate(SAMPLES, self.run_dir, interrupted)
        attempts, outcomes = read_events(self.run_dir, 3)
        self.assertEqual((attempts, set(outcomes)), ({"s0"}, {"s0"}))
        self.assertEqual(self.events()[-1], {"event": "request_released", "sample_id": "s1", "reason": "interrupted"})
        generate(SAMPLES, self.run_dir, interrupted)  # rerun: s1 and s2 are sent
        self.assertEqual(len(calls), 4)
        attempts, outcomes = read_events(self.run_dir, 3)
        self.assertEqual((len(attempts), set(outcomes)), (3, {"s0", "s1", "s2"}))

    def test_power_loss_mid_reservation_is_dropped_and_the_admission_is_sent_once(self):
        generate(SAMPLES[:1], self.run_dir, answer, budget=1)
        with self.ledger.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write('{"event": "request_reser')  # torn: the request was never sent
        attempts, _ = read_events(self.run_dir, 3)
        self.assertEqual(attempts, {"s0"})
        generate(SAMPLES, self.run_dir, answer)
        events = self.events()  # every line parses again
        reservations = [e["sample_id"] for e in events if e["event"] == "request_reserved"]
        self.assertEqual(reservations, ["s0", "s1", "s2"])

    def test_power_loss_mid_outcome_counts_the_request_as_interrupted(self):
        generate(SAMPLES[:1], self.run_dir, answer, budget=1)
        with self.ledger.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write('{"event": "request_reserved", "sample_id": "s1"}\n{"event": "outcome", "sam')
        attempts, outcomes = read_events(self.run_dir, 3)
        self.assertEqual((attempts, set(outcomes)), ({"s0", "s1"}, {"s0"}))
        generate(SAMPLES, self.run_dir, answer)
        attempts, outcomes = read_events(self.run_dir, 3)
        self.assertEqual((len(attempts), set(outcomes)), (3, {"s0", "s2"}))  # s1 is never re-sent

    def test_a_complete_event_missing_only_its_newline_is_kept(self):
        self.ledger.write_text('{"event": "request_reserved", "sample_id": "s0"}', encoding="utf-8")
        attempts, _ = read_events(self.run_dir, 3)
        self.assertEqual(attempts, {"s0"})
        generate(SAMPLES, self.run_dir, answer)
        self.assertEqual(len(self.events()), 5)  # s0 reserved (interrupted), s1 and s2 reserved and answered

    def test_a_malformed_line_in_the_middle_still_stops_the_run(self):
        self.ledger.write_text('{"event": "request_reser\n{"event": "request_reserved", "sample_id": "s0"}\n',
                               encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            read_events(self.run_dir, 3)


class APITimeoutError(Exception):
    """Stands in for openai.APITimeoutError: only the class name is recorded."""


class InternalServerError(Exception):
    status_code = 500


class TransportRetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def originals(self, failing):
        def call(record):
            if failing:
                raise failing.pop(0)
            return answer(record)
        generate(SAMPLES, self.run_dir, call)
        return read_events(self.run_dir, 3)

    def resend(self, attempts, outcomes, call, max_retries=1):
        return retry_transport_failures(SAMPLES, self.run_dir, attempts, outcomes, call, max_retries)

    def test_a_timed_out_original_is_sent_once_more_and_its_answer_is_used(self):
        attempts, outcomes = self.originals([APITimeoutError()])
        self.assertEqual(pending_transport_retries(SAMPLES, attempts, outcomes, self.run_dir, 1), 1)
        self.resend(attempts, outcomes, answer)
        merged, resends = merge_resends(self.run_dir, attempts, outcomes)
        self.assertTrue(all(o.get("result") for o in merged.values()))
        self.assertEqual(resends["transport_stats"]["transport_retry_recovered"], 1)
        self.assertEqual(pending_transport_retries(SAMPLES, attempts, outcomes, self.run_dir, 1), 0)

    def test_a_second_timeout_is_not_retried_again(self):
        attempts, outcomes = self.originals([APITimeoutError()])
        calls = []

        def timeout(record):
            calls.append(record)
            raise APITimeoutError()

        self.resend(attempts, outcomes, timeout)
        self.resend(attempts, outcomes, timeout)  # rerun
        self.assertEqual(len(calls), 1)
        merged, _ = merge_resends(self.run_dir, attempts, outcomes)
        self.assertEqual(sum(o.get("result") is None for o in merged.values()), 1)

    def test_a_request_cut_short_by_a_crash_is_resent(self):
        ledger = self.run_dir / "generation_events.jsonl"
        ledger.write_text('{"event": "request_reserved", "sample_id": "s0"}\n', encoding="utf-8")  # then the crash
        generate(SAMPLES, self.run_dir, answer)
        attempts, outcomes = read_events(self.run_dir, 3)
        self.assertNotIn("s0", outcomes)
        self.resend(attempts, outcomes, answer)
        merged, _ = merge_resends(self.run_dir, attempts, outcomes)
        self.assertEqual(set(merged), {"s0", "s1", "s2"})

    def test_http_errors_are_left_to_the_server_error_retries(self):
        attempts, outcomes = self.originals([InternalServerError()])
        self.assertEqual(pending_transport_retries(SAMPLES, attempts, outcomes, self.run_dir, 1), 0)

    def test_a_server_error_on_the_resend_gets_the_server_error_retries(self):
        attempts, outcomes = self.originals([APITimeoutError()])

        def server_error(record):
            raise InternalServerError()

        self.resend(attempts, outcomes, server_error)
        merged, resends = merge_resends(self.run_dir, attempts, outcomes)
        self.assertEqual(pending_server_retries(SAMPLES, resends["after_transport"], self.run_dir, 2), 2)
        retry_server_errors(SAMPLES, self.run_dir, resends["after_transport"], answer, 2)
        merged, _ = merge_resends(self.run_dir, attempts, outcomes)
        self.assertTrue(all(o.get("result") for o in merged.values()))

    def test_ctrl_c_during_a_resend_releases_it(self):
        attempts, outcomes = self.originals([APITimeoutError()])

        def interrupt(record):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.resend(attempts, outcomes, interrupt)
        reserved, _ = read_transport_retries(self.run_dir)
        self.assertEqual(sum(reserved.values()), 0)
        self.assertEqual(pending_transport_retries(SAMPLES, attempts, outcomes, self.run_dir, 1), 1)

    def test_ctrl_c_during_a_cut_off_retry_releases_it(self):
        def cut_off(record):
            return {"content": "", "finish_reason": "length"}

        generate(SAMPLES[:1], self.run_dir, cut_off, budget=1)
        _, outcomes = read_events(self.run_dir, 1)

        def interrupt(record):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            retry_cut_off(SAMPLES[:1], self.run_dir, outcomes, interrupt, 3)
        calls = []
        retry_cut_off(SAMPLES[:1], self.run_dir, outcomes, lambda r: calls.append(r) or answer(r), 3)
        self.assertEqual(len(calls), 1)


class RunLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.tmp.name)
        self.lock = self.run_dir / ".run.lock"

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_lock_records_its_owner_and_is_removed_after_the_run(self):
        with run_lock(self.run_dir):
            self.assertEqual(lock_owner(self.run_dir), os.getpid())
        self.assertFalse(self.lock.exists())

    def test_a_lock_left_by_a_dead_process_is_taken_over(self):
        finished = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                                  capture_output=True, text=True, check=True)
        dead = int(finished.stdout.strip())
        self.assertFalse(process_alive(dead))
        self.lock.write_text(str(dead), encoding="ascii")
        with run_lock(self.run_dir):
            self.assertEqual(lock_owner(self.run_dir), os.getpid())

    def test_a_lock_held_by_a_live_process_or_without_an_id_is_respected(self):
        for content in (str(os.getpid()), ""):
            with self.subTest(content=content or "no id"):
                self.lock.write_text(content, encoding="ascii")
                with self.assertRaises(RuntimeError):
                    with run_lock(self.run_dir):
                        pass
                self.assertTrue(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
