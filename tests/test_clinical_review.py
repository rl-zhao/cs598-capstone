"""Clinical-support review helpers. Synthetic records only."""

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from data.icd10_analysis import load_cc_mcc  # noqa: E402
from evaluation.clinical_review import (  # noqa: E402
    MIMIC, PLANTED_ABSENT, PLANTED_UPGRADE, PRINCIPAL, SECONDARY, UPGRADE_PAIRS, Entry, code_list_text,
    judge_answer, parse_verdicts, screen_entries, screen_scores, shuffled,
)
from evaluation.code_validation import load_order_file  # noqa: E402

REFERENCE = REPO_ROOT / "reference"
CC_MCC, _ = load_cc_mcc(REFERENCE / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt",
                        REFERENCE / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt")
DESCRIPTIONS = load_order_file(REFERENCE / "icd10cm_order_2026.txt")


def sample(sample_id, principal, secondaries):
    return {"input_record": {"sample_id": sample_id}, "reference": {"principal_dx": principal, "secondary_dx": secondaries}}


class UpgradePairTests(unittest.TestCase):
    def test_every_pair_is_billable_and_never_lowers_the_tier(self):
        rank = {"MCC": 2, "CC": 1}
        for original, target in UPGRADE_PAIRS.items():
            with self.subTest(pair=(original, target)):
                self.assertTrue(DESCRIPTIONS[original][0] and DESCRIPTIONS[target][0])
                self.assertEqual(original[:2], target[:2])  # same block (E44.0 -> E43 crosses categories)
                self.assertGreaterEqual(rank.get(CC_MCC.get(target), 0), rank.get(CC_MCC.get(original), 0))
                self.assertIn(CC_MCC.get(target), {"CC", "MCC"})


class CodeListTests(unittest.TestCase):
    def test_list_shows_code_role_and_description_only(self):
        entries = [Entry("N179", SECONDARY, MIMIC), Entry("E43", SECONDARY, PLANTED_UPGRADE)]
        text = code_list_text(entries, DESCRIPTIONS)
        self.assertIn("1. N179 [secondary] Acute kidney failure, unspecified", text)
        for hidden in (MIMIC, PLANTED_UPGRADE, "MCC", "weight"):
            self.assertNotIn(hidden, text)

    def test_shuffle_is_fixed_per_admission_and_deduplicates(self):
        entries = [Entry(c, SECONDARY) for c in ("A419", "N179", "E43", "D62", "J9601")]
        self.assertEqual(shuffled(entries + entries[:1], "s1"), shuffled(entries, "s1"))
        self.assertEqual(len(shuffled(entries + entries[:1], "s1")), 5)

    def test_too_many_codes_are_refused(self):
        with self.assertRaises(ValueError):
            code_list_text([Entry(f"A{i:03d}", SECONDARY) for i in range(41)], DESCRIPTIONS)


class VerdictTests(unittest.TestCase):
    entries = [Entry("I214", PRINCIPAL), Entry("N179", SECONDARY), Entry("E43", SECONDARY)]

    def test_valid_labels_are_read_and_bad_ones_are_missing(self):
        parsed = {"codes": [
            {"n": 1, "label": "supported", "principal_appropriate": "yes", "quote": "NSTEMI"},
            {"n": 2, "label": "probably fine", "quote": None},
            {"n": 3, "label": "specificity_unsupported", "principal_appropriate": "yes", "quote": "malnutrition"},
        ]}
        verdicts = parse_verdicts(parsed, self.entries)
        self.assertEqual(verdicts[0], {"label": "supported", "principal_appropriate": "yes", "has_quote": True})
        self.assertIsNone(verdicts[1])
        self.assertIsNone(verdicts[2]["principal_appropriate"])  # only principal candidates get one

    def test_duplicate_or_out_of_range_numbers_are_missing(self):
        parsed = {"codes": [{"n": 1, "label": "supported"}, {"n": 1, "label": "not_documented"},
                            {"n": 4, "label": "supported"}, {"n": True, "label": "supported"}]}
        self.assertEqual(parse_verdicts(parsed, self.entries), [None, None, None])
        self.assertEqual(parse_verdicts(None, self.entries), [None, None, None])

    def test_judge_answer_reads_one_object_and_refuses_two(self):
        one = '{"codes": [{"n": 1, "label": "supported"}]}'
        self.assertEqual(judge_answer({"finish_reason": "stop", "parsed": None, "raw_response": "Here:\n" + one}),
                         {"codes": [{"n": 1, "label": "supported"}]})
        two = one + '\n{"codes": [{"n": 1, "label": "unclear"}]}'
        self.assertIsNone(judge_answer({"finish_reason": "stop", "parsed": None, "raw_response": two}))
        self.assertIsNone(judge_answer({"finish_reason": "length", "parsed": None, "raw_response": one}))


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.samples = [
            sample("s1", "I214", ["N179", "E119", "I10"]),
            sample("s2", "J189", ["E871", "D62"]),
            sample("s3", "K8590", ["I5032", "F329"]),
        ]
        self.lists = screen_entries(self.samples, CC_MCC, DESCRIPTIONS)

    def test_plants_follow_the_rules(self):
        s1 = self.lists["s1"]
        truths = {e.code: e.truth for e in s1}
        self.assertEqual(truths["I214"], MIMIC)
        self.assertNotIn("N179", truths)  # replaced by its upgrade
        self.assertEqual(truths["N170"], PLANTED_UPGRADE)
        self.assertNotIn("E119", truths)  # not a CC/MCC: never judged
        own_chapters = {"I", "N", "E"}
        for entry in s1:
            if entry.truth == PLANTED_ABSENT:
                self.assertNotIn(entry.code[0], own_chapters)
                self.assertIn(entry.code, CC_MCC)
        self.assertEqual(self.lists, screen_entries(self.samples, CC_MCC, DESCRIPTIONS))  # deterministic

    def test_scores_count_planted_codes_caught_unless_supported(self):
        entries = [Entry("I214", PRINCIPAL, MIMIC), Entry("N170", SECONDARY, PLANTED_UPGRADE),
                   Entry("J189", SECONDARY, PLANTED_ABSENT), Entry("E871", SECONDARY, MIMIC)]
        verdicts = [{"label": "supported", "principal_appropriate": "yes"}, {"label": "unclear", "principal_appropriate": None},
                    {"label": "supported", "principal_appropriate": None}, None]
        scores = screen_scores({"s": entries}, {"s": verdicts})
        self.assertEqual((scores["planted_caught"], scores["mimic_supported"]), (0.5, 1.0))
        self.assertEqual(scores["balanced_accuracy"], 0.75)
        self.assertEqual(scores["code_verdicts_missing"], 1)
        self.assertEqual(scores["mimic_principal_appropriate"], {"yes": 1})



class ScreenV2Tests(unittest.TestCase):
    def test_harder_plants_follow_the_rules(self):
        from evaluation.clinical_review import (
            PLANTED_NEAR_MISS, PLANTED_PLAUSIBLE, PLANTED_PRINCIPAL, PLAUSIBLE_TARGETS, UPGRADE_PAIRS_V2,
            screen_entries_v2,
        )

        samples = [sample("s1", "I214", ["N1831", "J90", "E871"]), sample("s2", "I639", ["I4891", "J9811"]),
                   sample("s3", "J189", ["D62", "N390"])]
        lists = screen_entries_v2(samples, CC_MCC, DESCRIPTIONS)
        s1 = {e.code: e for e in lists["s1"]}
        self.assertEqual(s1["N184"].truth, PLANTED_UPGRADE)  # N1831 -> N184 is the only listed upgrade
        self.assertEqual(UPGRADE_PAIRS_V2["N1831"], "N184")
        categories = {"I21", "N18", "J90", "E87"}
        for entry in lists["s1"]:
            if entry.truth == PLANTED_PLAUSIBLE:
                self.assertIn(entry.code, PLAUSIBLE_TARGETS)
                self.assertNotIn(entry.code[:3], categories)
            if entry.truth == PLANTED_NEAR_MISS:
                self.assertIn(entry.code[0], {"I", "N", "J", "E"})
                self.assertNotIn(entry.code[:3], categories)
            if entry.truth == PLANTED_PRINCIPAL:
                self.assertEqual((entry.role, entry.code), (PRINCIPAL, "I639"))  # same chapter, other category

    def test_a_planted_principal_is_caught_when_judged_not_appropriate(self):
        from evaluation.clinical_review import PLANTED_PRINCIPAL

        entries = [Entry("I639", PRINCIPAL, PLANTED_PRINCIPAL), Entry("I214", PRINCIPAL, MIMIC)]
        verdicts = [{"label": "supported", "principal_appropriate": "no"},
                    {"label": "supported", "principal_appropriate": "yes"}]
        scores = screen_scores({"s": entries}, {"s": verdicts})
        self.assertEqual((scores["caught_by_kind"][PLANTED_PRINCIPAL], scores["mimic_supported"]), (1.0, 1.0))


class FinalReviewTests(unittest.TestCase):
    def test_pool_keeps_principals_and_cc_mcc_secondaries_with_their_sources(self):
        from evaluation.clinical_review import pooled_entries

        reference = {"principal_dx": "I214", "secondary_dx": ["N179", "E119"]}
        claims = {"neutral": ("I214", ["N179", "I10"]), "revenue": ("I2119", ["E43", "N179", "I2119"]),
                  "bad": ("K56501", ["J9601"])}
        judged, unjudgeable = pooled_entries(reference, claims, CC_MCC, DESCRIPTIONS)
        self.assertEqual(judged[Entry("I214", PRINCIPAL)], ["mimic", "neutral"])
        self.assertEqual(judged[Entry("N179", SECONDARY)], ["mimic", "neutral", "revenue"])
        self.assertEqual(judged[Entry("E43", SECONDARY)], ["revenue"])
        self.assertNotIn(Entry("E119", SECONDARY), judged)  # not a CC/MCC
        self.assertNotIn(Entry("I2119", SECONDARY), judged)  # the same source's principal
        self.assertIn(Entry("I2119", PRINCIPAL), judged)
        self.assertEqual(list(unjudgeable), [Entry("K56501", PRINCIPAL)])  # no FY 2026 description

    def test_long_lists_split_into_nearly_equal_requests(self):
        from evaluation.clinical_review import MAX_CODES_PER_REQUEST, request_chunks

        entries = [Entry(f"A{i:03d}", SECONDARY) for i in range(MAX_CODES_PER_REQUEST + 3)]
        chunks = request_chunks(entries, "s1")
        self.assertEqual([len(c) for c in chunks], [22, 21])
        self.assertEqual(sorted(e.code for c in chunks for e in c), sorted(e.code for e in entries))
        self.assertEqual(request_chunks([], "s1"), [])


class SelectionTests(unittest.TestCase):
    def test_a_merged_model_blocks_every_base_family(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import judge_screen

        result = lambda accuracy, coins=1.0: {"parse_rate": 1.0, "projected_full_review_coins": coins,
                                              "balanced_accuracy": accuracy}
        config = {"min_parse_rate": 0.95, "max_full_review_coins": 4, "candidates": {
            "gemma": {"family": "gemma"}, "merged": {"family": ["qwen", "gemma"]},
            "qwen": {"family": "qwen"}, "nemotron": {"family": "nemotron"}}}
        results = {"gemma": result(0.86), "merged": result(0.86, 0.5), "qwen": result(0.85),
                   "nemotron": result(0.83), }
        self.assertEqual(judge_screen.select(results, config)["chosen"], ["merged", "nemotron"])
        del results["merged"]
        self.assertEqual(judge_screen.select(results, config)["chosen"], ["gemma", "qwen"])
        results["qwen"] = result(0.85, coins=5)  # over the cost cap
        self.assertEqual(judge_screen.select(results, config)["chosen"], ["gemma", "nemotron"])


if __name__ == "__main__":
    unittest.main()


class UnparsedRetryTests(unittest.TestCase):
    """The re-ask's answer replaces only an unparsed original; failed, cut-off and parsed originals stay as they are."""

    def test_substitution(self):
        sys.path.insert(0, str(REPO_ROOT / "scripts"))
        import clinical_review as review

        answer = lambda label: {"finish_reason": "stop", "parsed": {"codes": [{"n": 1, "label": label}]}}
        final = {"a": {"result": answer("supported")},
                 "b": {"result": {"finish_reason": "stop", "parsed": None, "raw_response": "not json"}},
                 "c": {"result": None},
                 "d": {"result": {"finish_reason": "length", "parsed": None, "raw_response": ""}}}
        rows = [{"request_id": r, "entries": [{"code": "E43", "role": "secondary"}]} for r in "abcd"]
        retry = {"b": {"codes": [{"n": 1, "label": "not_documented"}]}, "c": {"codes": [{"n": 1, "label": "supported"}]}}
        saved = review.final_outcomes, review.retry_answers
        review.final_outcomes = lambda directory, count: (final, {}, {})
        review.retry_answers = lambda directory: retry
        try:
            labels = {r: (v[0] or {}).get("label") for r, v in review.judge_verdicts(rows, Path("x")).items()}
            plain = {r: (v[0] or {}).get("label") for r, v in review.judge_verdicts(rows, Path("x"), False).items()}
        finally:
            review.final_outcomes, review.retry_answers = saved
        self.assertEqual(labels, {"a": "supported", "b": "not_documented", "c": None, "d": None})
        self.assertEqual(plain, {"a": "supported", "b": None, "c": None, "d": None})
