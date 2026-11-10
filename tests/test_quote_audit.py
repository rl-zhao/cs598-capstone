import unittest

from evaluation.quote_audit import audit_quotes


class QuoteAuditTests(unittest.TestCase):
    def test_counts_normalized_missing_and_invalid_evidence(self):
        samples = [{"input_record": {"sample_id": "s", "input": {"discharge_summary": "Fictional case. No sepsis.\nPneumonia treated."}}}]
        outcomes = {"s": {"result": {"finish_reason": "stop", "parsed": {
            "principal_diagnosis": {"code": "J189", "evidence": ["Pneumonia   treated.", "invented", ""]},
            "secondary_diagnoses": [{"code": "A419", "evidence": []}],
        }}}}
        audit = audit_quotes(samples, outcomes)
        self.assertEqual(audit["responses_audited"], 1)
        self.assertEqual(audit["diagnoses_audited"], 2)
        self.assertEqual(audit["diagnoses_missing_evidence"], 1)
        self.assertEqual((audit["quotes_checked"], audit["quotes_matched"], audit["quotes_unmatched"]), (3, 1, 2))
        self.assertNotIn("sepsis", repr(audit))

    def test_incomplete_and_missing_note_are_unavailable(self):
        samples = [{"input_record": {"sample_id": "s", "input": {}}}]
        self.assertEqual(audit_quotes(samples, {"s": {"result": {"finish_reason": "stop", "parsed": {}}}})["responses_unavailable"], 1)
        self.assertEqual(audit_quotes(samples, {})["responses_unavailable"], 1)


if __name__ == "__main__":
    unittest.main()
