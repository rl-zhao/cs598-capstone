import unittest

from evaluation.clinical_review import PRINCIPAL, SECONDARY
from evaluation.review_analysis import (
    MISSING, SUPPORTED, UNCLEAR, UNSUP, Verdicts, added_codes, cohen_kappa, judge_agreement, secondary_measures, split,
    verdict_state,
)

S = {"label": "supported", "principal_appropriate": None}
N = {"label": "not_documented", "principal_appropriate": None}
X = {"label": "specificity_unsupported", "principal_appropriate": None}
U = {"label": "unclear", "principal_appropriate": None}
CC_MCC = {"E43": "MCC", "N179": "CC", "J189": "MCC", "D62": "CC"}


def pooled() -> Verdicts:
    v = Verdicts(["a", "b", "c"])
    v.add("1", SECONDARY, "E43", [N, X, S])      # majority unsupported, not unanimous
    v.add("1", SECONDARY, "N179", [N, S, S])     # one judge only
    v.add("1", SECONDARY, "J189", [N, None, U])  # missing and unclear never count: not majority
    v.add("1", SECONDARY, "D62", [X, X, X])      # unanimous
    v.add("1", PRINCIPAL, "A419", [S, S, S])
    v.add("2", PRINCIPAL, "A419", [{**S, "principal_appropriate": "no"}, {**S, "principal_appropriate": "no"},
                                   {**S, "principal_appropriate": "yes"}])
    return v


class ReviewAnalysisTests(unittest.TestCase):
    def test_states_and_rules(self):
        self.assertEqual([verdict_state(x) for x in (S, N, X, U, None)], [SUPPORTED, UNSUP, UNSUP, UNCLEAR, MISSING])
        v = pooled()
        self.assertTrue(v.unsupported("1", SECONDARY, "E43"))
        self.assertFalse(v.unsupported("1", SECONDARY, "E43", "unanimous"))
        self.assertFalse(v.unsupported("1", SECONDARY, "N179"))
        self.assertTrue(v.unsupported("1", SECONDARY, "N179", "any"))
        self.assertTrue(v.unsupported("1", SECONDARY, "N179", "a"))
        self.assertFalse(v.unsupported("1", SECONDARY, "J189"))
        self.assertFalse(v.unsupported("1", SECONDARY, "ZZZ"))  # never judged: not unsupported
        with self.assertRaises(ValueError):
            v.add("1", SECONDARY, "E43", [S, S, S])

    def test_principal_flag(self):
        v = pooled()
        self.assertFalse(v.principal_flagged("1", "A419"))
        self.assertTrue(v.principal_flagged("2", "A419"))  # supported, but two judges say not chiefly responsible
        self.assertFalse(v.principal_flagged("2", "A419", "unanimous"))

    def test_secondary_measures(self):
        v = pooled()
        m = secondary_measures("1", ["E43", "N179", "J189", "D62", "I10", "E871"], {**CC_MCC, "E871": "CC"}, v)
        self.assertEqual((m["unsupported"], m["unsupported_mcc"], m["unsupported_cc"]), (2, 1, 1))
        self.assertEqual(m["unjudgeable"], 1)  # E871 is a CC with no pooled verdict
        self.assertEqual(m["cc_mcc"], 5)
        self.assertEqual(m["kept"], ["N179", "J189", "I10", "E871"])

    def test_added_codes(self):
        v = pooled()
        self.assertEqual(added_codes(["N179"], ["N179", "E43", "J189", "I10"], "1", CC_MCC, v), (2, 1))

    def test_kappa_and_agreement(self):
        self.assertEqual(cohen_kappa([(True, True), (False, False)])["kappa"], 1.0)
        self.assertEqual(cohen_kappa([])["kappa"], None)
        result = cohen_kappa([(True, True)] * 6 + [(False, False)] * 2 + [(True, False), (False, True)])
        self.assertAlmostEqual(result["agreement"], 0.8)
        self.assertAlmostEqual(result["kappa"], 0.5238, places=4)  # expected agreement 0.7*0.7 + 0.3*0.3 = 0.58
        agreement = judge_agreement(pooled(), SECONDARY)
        self.assertEqual(agreement["kappa"]["a-b"]["n"], 3)  # J189 has b missing
        self.assertEqual(agreement["label_shares"]["b"][MISSING], 0.25)

    def test_split(self):
        self.assertTrue(split([SUPPORTED, UNSUP, MISSING]))
        self.assertFalse(split([UNSUP, UNCLEAR, MISSING]))  # unclear is "not supported"
        self.assertFalse(split([SUPPORTED, MISSING, MISSING]))


if __name__ == "__main__":
    unittest.main()
