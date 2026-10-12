import unittest

from data.icd10_analysis import (
    CodeStats,
    build_similarity_clusters,
    build_cross_category_components,
    code_similarity,
    compute_cross_category_associations,
    display_code,
    jaccard,
    normalize_code,
    rank_candidate_pairs,
    tokenize_description,
)


class Icd10AnalysisTests(unittest.TestCase):
    def test_code_normalization_and_display(self):
        self.assertEqual(normalize_code("i50.21"), "I5021")
        self.assertEqual(display_code("I5021"), "I50.21")

    def test_similarity_helpers(self):
        left = tokenize_description("Acute systolic heart failure")
        right = tokenize_description("Chronic systolic heart failure")
        self.assertGreater(jaccard(left, right), 0.5)
        self.assertGreater(code_similarity("I5021", "I5022"), 0.7)

    def test_clusters_do_not_cross_categories(self):
        stats = {
            "I5021": CodeStats("Acute systolic heart failure", principal_count=20),
            "I5022": CodeStats("Chronic systolic heart failure", principal_count=20),
            "J9601": CodeStats("Acute respiratory failure with hypoxia", principal_count=20),
        }
        clusters = build_similarity_clusters(stats, lexical_threshold=0.5)
        self.assertEqual(clusters["I5021"], clusters["I5022"])
        self.assertNotEqual(clusters["I5021"], clusters["J9601"])

    def test_candidate_pair_requires_contrast(self):
        left = CodeStats("Acute systolic heart failure", principal_count=20)
        right = CodeStats("Chronic systolic heart failure", principal_count=25)
        left.hcfa_drgs["291"] = 10
        right.hcfa_drgs["292"] = 12
        pairs = rank_candidate_pairs(
            {"I5021": left, "I5022": right},
            minimum_principal_count=10,
            lexical_threshold=0.5,
            limit=10,
        )
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0].modal_drg_a, "291")
        self.assertEqual(pairs[0].modal_drg_b, "292")

    def test_cross_category_metrics_are_directional(self):
        stats = {
            "A419": CodeStats("Sepsis, unspecified organism", occurrence_count=4, principal_count=4),
            "R6520": CodeStats("Severe sepsis without septic shock", occurrence_count=2),
            "N179": CodeStats("Acute kidney failure, unspecified", occurrence_count=2),
        }
        admissions = [
            ("1", "A419", frozenset({"A419", "R6520", "N179"})),
            ("2", "A419", frozenset({"A419", "R6520"})),
            ("3", "A419", frozenset({"A419", "N179"})),
            ("4", "A419", frozenset({"A419"})),
        ]
        associations, category_rows, diagnostics = compute_cross_category_associations(
            admissions,
            stats,
            minimum_principal_count=1,
            minimum_secondary_count=1,
            minimum_pair_count=1,
        )
        severe_sepsis = next(item for item in associations if item.secondary_code == "R6520")
        self.assertEqual(severe_sepsis.cooccurrence_count, 2)
        self.assertAlmostEqual(severe_sepsis.confidence, 0.5)
        self.assertAlmostEqual(severe_sepsis.reverse_confidence, 1.0)
        self.assertAlmostEqual(severe_sepsis.lift, 1.0)
        self.assertEqual(diagnostics["admissions_scanned"], 4)
        self.assertTrue(any(row["secondary_category"] == "R65" for row in category_rows))

    def test_strong_cross_category_components(self):
        stats = {
            "A419": CodeStats("Sepsis", occurrence_count=100, principal_count=100),
            "R6520": CodeStats("Severe sepsis", occurrence_count=50),
        }
        associations, _, _ = compute_cross_category_associations(
            [
                (str(index), "A419", frozenset({"A419", "R6520"}))
                for index in range(50)
            ]
            + [
                (str(index), "A419", frozenset({"A419"}))
                for index in range(50, 100)
            ],
            stats,
            minimum_principal_count=1,
            minimum_secondary_count=1,
            minimum_pair_count=1,
        )
        components = build_cross_category_components(
            associations, minimum_count=25, minimum_lift=1.0, minimum_confidence=0.02
        )
        self.assertEqual(components["A419"][0], components["R6520"][0])


if __name__ == "__main__":
    unittest.main()
