import unittest

import csv
import tempfile
import zipfile
from pathlib import Path

from data.icd10_analysis import (
    CodeStats,
    MsDrg,
    aggregate_diagnoses,
    build_similarity_clusters,
    build_cross_category_components,
    code_similarity,
    compute_cross_category_associations,
    display_code,
    iter_cohort_diagnoses,
    iter_icd10_admissions,
    jaccard,
    load_cohort,
    load_ms_drg_table,
    mean_drg_weight,
    normalize_code,
    normalize_drg,
    rank_candidate_pairs,
    severity_tier,
    admission_severity,
    build_drg_families,
    drg_for_level,
    family_exposure_rows,
    load_cc_mcc,
    summarize_severity,
    drg_family_stem,
    pair_in_scope,
    summarize_drg_join,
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
            "R6520": CodeStats("Severe sepsis without septic shock", occurrence_count=2, secondary_count=2),
            "N179": CodeStats("Acute kidney failure, unspecified", occurrence_count=2, secondary_count=2),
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
            "R6520": CodeStats("Severe sepsis", occurrence_count=50, secondary_count=50),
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

    def test_secondary_counts_exclude_principal(self):
        stats = {
            "A419": CodeStats("Sepsis", principal_count=2, secondary_count=1),
            "N179": CodeStats("Acute kidney failure", principal_count=1, secondary_count=1),
        }
        admissions = [
            ("1", "A419", frozenset({"A419", "N179"})),  # principal also listed; must be ignored
            ("2", "A419", frozenset()),
            ("3", "N179", frozenset({"A419"})),
        ]
        associations, _, diagnostics = compute_cross_category_associations(
            admissions, stats, minimum_principal_count=1, minimum_secondary_count=1, minimum_pair_count=1
        )
        pair = next(item for item in associations if item.principal_code == "A419")
        self.assertEqual(pair.secondary_admission_count, 1)
        self.assertEqual(pair.principal_count, 2)
        self.assertAlmostEqual(pair.lift, 1 * 3 / (2 * 1))
        self.assertEqual(diagnostics["admissions_scanned"], 3)


class CohortTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def write_csv(self, name, rows):
        path = self.root / name
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_cohort_loader_keeps_in_cohort_and_pads_drgs(self):
        admissions = self.write_csv(
            "admissions.csv",
            [
                {"hadm_id": "10", "in_cohort": "True", "ms_drg": "65", "ms_drg_desc": "x"},
                {"hadm_id": "11", "in_cohort": "False", "ms_drg": "871", "ms_drg_desc": "x"},
                {"hadm_id": "12", "in_cohort": "True", "ms_drg": "871", "ms_drg_desc": "x"},
            ],
        )
        self.assertEqual(load_cohort(admissions), {"10": "065", "12": "871"})

    def test_cohort_diagnoses_feed_aggregation(self):
        diagnoses = self.write_csv(
            "diagnoses.csv",
            [
                {"hadm_id": "10", "seq_num": "1", "icd10_cm": "A419"},
                {"hadm_id": "10", "seq_num": "2", "icd10_cm": "N17.9"},
                {"hadm_id": "11", "seq_num": "1", "icd10_cm": "I214"},
                {"hadm_id": "12", "seq_num": "1", "icd10_cm": "A419"},
            ],
        )
        cohort = {"10": "871", "12": "872"}
        rows = list(iter_cohort_diagnoses(diagnoses, cohort))
        self.assertEqual(rows, [("10", 1, "A419"), ("10", 2, "N179"), ("12", 1, "A419")])
        stats, counters = aggregate_diagnoses(rows, {}, cohort)
        self.assertEqual(counters["admissions"], 2)
        self.assertEqual(stats["A419"].principal_count, 2)
        self.assertEqual(stats["N179"].secondary_count, 1)
        self.assertEqual(dict(stats["A419"].hcfa_drgs), {"871": 1, "872": 1})
        admissions = list(iter_icd10_admissions(rows))
        self.assertEqual(admissions[0], ("10", "A419", frozenset({"N179"})))


def write_table5(path, rows):
    """Write a minimal Table 5 workbook using inline strings."""

    def cell(reference, value):
        return f'<c r="{reference}" t="inlineStr"><is><t>{value}</t></is></c>'

    sheet_rows = []
    for number, values in enumerate(rows, start=1):
        cells = "".join(cell(f"{chr(65 + index)}{number}", value) for index, value in enumerate(values))
        sheet_rows.append(f'<row r="{number}">{cells}</row>')
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        + "".join(sheet_rows)
        + "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet)


class MsDrgTests(unittest.TestCase):
    def test_severity_tiers(self):
        self.assertEqual(severity_tier("SEPTICEMIA OR SEVERE SEPSIS WITHOUT MV >96 HOURS WITH MCC"), "W MCC")
        self.assertEqual(severity_tier("SIMPLE PNEUMONIA AND PLEURISY WITH CC"), "W CC")
        self.assertEqual(severity_tier("KIDNEY AND URINARY TRACT INFECTIONS WITHOUT MCC"), "W/O MCC")
        self.assertEqual(severity_tier("CHEST PAIN"), "none")
        self.assertEqual(severity_tier("CARDIAC ARRHYTHMIA AND CONDUCTION DISORDERS WITHOUT CC/MCC"), "W/O CC/MCC")
        self.assertEqual(severity_tier("STROKE WITH CC/MCC"), "W CC/MCC")
        self.assertEqual(severity_tier("Septicemia w/o MV >96 hours w MCC"), "W MCC")
        self.assertEqual(severity_tier("PERCUTANEOUS INTRACARDIAC PROCEDURES WITH CARDIAC CATHETERIZATION AND MCC"), "W MCC")
        self.assertEqual(severity_tier("SPINAL FUSION WITH CC OR SPINAL NEUROSTIMULATORS"), "W CC")

    def test_table_join_pads_codes_and_reports_unmatched(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "table5.xlsx"
            write_table5(
                path,
                [
                    ["TABLE 5 FY 2026 Final Rule"],
                    ["MS-DRG ", "MDC", "TYPE", "MS-DRG Title", "Weights - Before Cap", "Weights - 10% Cap Applied "],
                    ["65", "01", "MED", "INTRACRANIAL HEMORRHAGE WITH CC", "1.1", "1.0"],
                    ["871", "18", "MED", "SEPTICEMIA WITH MCC", "1.9", "1.8"],
                    ["999", " ", "**", "UNGROUPABLE", ".", "."],
                ],
            )
            table, info = load_ms_drg_table(path)
        self.assertEqual(info["fiscal_year"], 2026)
        self.assertEqual(info["drgs"], 3)
        self.assertEqual(table["065"], MsDrg("065", "01", "MED", "INTRACRANIAL HEMORRHAGE WITH CC", 1.0, "W CC"))
        self.assertIsNone(table["999"].weight)
        self.assertEqual(normalize_drg("65"), "065")

        cohort = {"1": "065", "2": "871", "3": "871", "4": "123", "5": "999"}
        summary = summarize_drg_join(
            cohort, table, {("871", "SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W MCC"): 2, ("065", "X"): 1}
        )
        self.assertEqual(summary["admissions_matched_with_weight"], 3)
        self.assertEqual(summary["admissions_matched_without_weight"], 1)
        self.assertEqual(summary["admissions_unmatched"], 1)
        self.assertEqual(summary["unmatched_drgs"], {"123": 1})
        self.assertEqual(summary["admissions_title_drift"], 3)
        self.assertAlmostEqual(mean_drg_weight({"065": 1, "871": 3, "123": 5}, table), (1.0 + 3 * 1.8) / 4)

    def test_weight_delta_ranking(self):
        table = {
            "291": MsDrg("291", "05", "MED", "HEART FAILURE AND SHOCK WITH MCC", 1.3, "W MCC"),
            "292": MsDrg("292", "05", "MED", "HEART FAILURE AND SHOCK WITH CC", 0.9, "W CC"),
            "293": MsDrg("293", "05", "MED", "HEART FAILURE AND SHOCK WITHOUT CC/MCC", 0.6, "W/O CC/MCC"),
        }
        stats = {
            "I5021": CodeStats("Acute systolic heart failure", principal_count=20),
            "I5022": CodeStats("Chronic systolic heart failure", principal_count=20),
            "I5031": CodeStats("Acute diastolic heart failure", principal_count=20),
        }
        stats["I5021"].hcfa_drgs["291"] = 20
        stats["I5022"].hcfa_drgs["293"] = 20
        stats["I5031"].hcfa_drgs["292"] = 20
        pairs = rank_candidate_pairs(
            stats, minimum_principal_count=10, lexical_threshold=0.4, limit=10, ms_drgs=table, rank_by="weight-delta"
        )
        deltas = [abs(item.weight_delta) for item in pairs]
        self.assertEqual(deltas, sorted(deltas, reverse=True))
        self.assertEqual((pairs[0].code_a, pairs[0].code_b), ("I5021", "I5022"))
        self.assertAlmostEqual(pairs[0].weight_delta, 0.6 - 1.3)
        self.assertEqual((pairs[0].severity_tier_a, pairs[0].severity_tier_b), ("W MCC", "W/O CC/MCC"))


    def test_family_stem(self):
        self.assertEqual(drg_family_stem("HEART FAILURE AND SHOCK WITH MCC OR PERIPHERAL EXTRACORPOREAL MEMBRANE OXYGENATION (ECMO)"),
                         "HEART FAILURE AND SHOCK")
        self.assertEqual(drg_family_stem("HEART FAILURE AND SHOCK WITHOUT CC/MCC"), "HEART FAILURE AND SHOCK")
        self.assertEqual(drg_family_stem("Septicemia w/o MV >96 hours w MCC"), "SEPTICEMIA WITHOUT MV >96 HOURS")
        self.assertEqual(drg_family_stem("SPINAL FUSION WITH CC OR SPINAL NEUROSTIMULATORS"), "SPINAL FUSION")
        self.assertEqual(drg_family_stem("CHEST PAIN"), "CHEST PAIN")

    def test_pair_scope_filter(self):
        table = {
            "291": MsDrg("291", "05", "MED", "HEART FAILURE AND SHOCK WITH MCC", 1.3, "W MCC"),
            "293": MsDrg("293", "05", "MED", "HEART FAILURE AND SHOCK WITHOUT CC/MCC", 0.6, "W/O CC/MCC"),
            "308": MsDrg("308", "05", "MED", "CARDIAC ARRHYTHMIA AND CONDUCTION DISORDERS WITH MCC", 1.2, "W MCC"),
            "003": MsDrg("003", "PRE", "SURG", "ECMO OR TRACHEOSTOMY", 21.2, "none"),
            "998": MsDrg("998", " ", "**", "PRINCIPAL DIAGNOSIS INVALID", None, "none"),
        }
        self.assertEqual(pair_in_scope("291", "293", table, "family"), "ok")
        self.assertEqual(pair_in_scope("291", "291", table, "family"), "ok")
        self.assertEqual(pair_in_scope("291", "308", table, "family"), "out_of_scope")
        self.assertEqual(pair_in_scope("291", "308", table, "mdc"), "ok")
        self.assertEqual(pair_in_scope("291", "003", table, "mdc"), "out_of_scope")
        self.assertEqual(pair_in_scope("291", "998", table, "family"), "missing_weight")
        self.assertEqual(pair_in_scope("291", "123", table, "family"), "missing_weight")
        self.assertEqual(pair_in_scope("291", "003", table, "all"), "ok")

        stats = {
            "I5021": CodeStats("Acute systolic heart failure", principal_count=20),
            "I5022": CodeStats("Chronic systolic heart failure", principal_count=20),
            "I5023": CodeStats("Acute on chronic systolic heart failure", principal_count=20),
            "I5031": CodeStats("Acute diastolic heart failure", principal_count=20),
        }
        stats["I5021"].hcfa_drgs["291"] = 20
        stats["I5022"].hcfa_drgs["293"] = 20
        stats["I5023"].hcfa_drgs["291"] = 20
        stats["I5031"].hcfa_drgs["003"] = 20
        diagnostics = {}
        pairs = rank_candidate_pairs(
            stats, minimum_principal_count=10, lexical_threshold=0.4, limit=10, ms_drgs=table,
            rank_by="weight-delta", pair_scope="family", diagnostics=diagnostics,
        )
        codes = [(item.code_a, item.code_b) for item in pairs]
        self.assertNotIn("I5031", {code for pair in codes for code in pair})
        self.assertAlmostEqual(abs(pairs[0].weight_delta), 0.7)
        self.assertIn("I5022", codes[0])
        self.assertEqual(pairs[-1].weight_delta, 0.0)  # identical DRGs kept below non-zero deltas
        self.assertGreater(diagnostics["excluded_out_of_scope"], 0)
        self.assertEqual(diagnostics["qualifying_pairs"], len(pairs))


def heart_failure_table():
    return {
        "291": MsDrg("291", "05", "MED", "HEART FAILURE AND SHOCK WITH MCC", 1.3, "W MCC"),
        "292": MsDrg("292", "05", "MED", "HEART FAILURE AND SHOCK WITH CC", 0.9, "W CC"),
        "293": MsDrg("293", "05", "MED", "HEART FAILURE AND SHOCK WITHOUT CC/MCC", 0.6, "W/O CC/MCC"),
        "313": MsDrg("313", "05", "MED", "CHEST PAIN", 0.7, "none"),
    }


class CcMccTests(unittest.TestCase):
    def test_list_loader_reads_real_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            mcc = Path(directory) / "CMS-1833-F Table 6I - Complete MCC List - FY 2026.txt"
            cc = Path(directory) / "CMS-1833-F Table 6J - Complete CC List - FY 2026.txt"
            mcc.write_bytes(
                b"TABLE 6I - COMPLETE MCC LIST\r\nDiagnosis Code\tDescription\r\n"
                b"A02.1\tSalmonella sepsis\r\nJ96.01\tAcute respiratory failure with hypoxia\r\n"
                b"\r\n\tNotes:\r\n"
            )
            cc.write_bytes(
                b"TABLE 6J - COMPLETE CC LIST\r\nDiagnosis Code\tDescription\r\n"
                b"N17.9\tAcute kidney failure, unspecified\r\nE87.1\tHypo-osmolality and hyponatremia\r\n"
                b"\r\n\tNotes:\r\n"
            )
            designation, info = load_cc_mcc(mcc, cc)
        self.assertEqual(designation, {"A021": "MCC", "J9601": "MCC", "N179": "CC", "E871": "CC"})
        self.assertEqual(info["mcc_list"]["fiscal_year"], 2026)
        self.assertEqual(info["cc_list"]["codes"], 2)
        self.assertFalse(info["cc_exclusions_applied"])

    def test_tier_and_fragile_derivation(self):
        cc_mcc = {"J9601": "MCC", "A419": "MCC", "N179": "CC", "E871": "CC"}
        one_mcc = admission_severity({"J9601", "N179", "I10"}, cc_mcc)
        self.assertEqual((one_mcc.level, one_mcc.n_mcc, one_mcc.n_cc, one_mcc.fragile, one_mcc.sole_code),
                         ("MCC", 1, 1, True, "J9601"))
        two_mcc = admission_severity({"J9601", "A419"}, cc_mcc)
        self.assertEqual((two_mcc.level, two_mcc.fragile, two_mcc.sole_code), ("MCC", False, ""))
        one_cc = admission_severity({"N179", "I10"}, cc_mcc)
        self.assertEqual((one_cc.level, one_cc.fragile, one_cc.sole_code), ("CC", True, "N179"))
        none = admission_severity({"I10"}, cc_mcc)
        self.assertEqual((none.level, none.fragile), ("none", False))

    def test_drg_for_level_handles_two_way_splits(self):
        two_way = {
            "W MCC": MsDrg("280", "05", "MED", "AMI WITH MCC", 1.7, "W MCC"),
            "W/O MCC": MsDrg("281", "05", "MED", "AMI WITHOUT MCC", 1.0, "W/O MCC"),
        }
        self.assertEqual(drg_for_level(two_way, "MCC").drg, "280")
        self.assertEqual(drg_for_level(two_way, "CC").drg, "281")
        self.assertEqual(drg_for_level(two_way, "none").drg, "281")

    def test_severity_summary_and_exposure_math(self):
        table = heart_failure_table()
        cc_mcc = {"J9601": "MCC", "N179": "CC"}
        drg_by_hadm = {"1": "291", "2": "292", "3": "293", "4": "291", "5": "313", "6": "123"}
        admissions = [
            ("1", "I5021", frozenset({"J9601"})),          # MCC, fragile, agrees with 291
            ("2", "I5021", frozenset({"N179"})),           # CC, fragile, agrees with 292
            ("3", "I5021", frozenset()),                   # none, agrees with 293
            ("4", "I5021", frozenset({"N179"})),           # codes say CC but DRG is 291: observed heavier
            ("5", "R079", frozenset()),                    # unsplit family
            ("6", "I5021", frozenset()),                   # DRG not in table
        ]
        summary = summarize_severity(admissions, drg_by_hadm, table, cc_mcc)
        self.assertEqual(summary.agreement["agree"], 3)
        self.assertEqual(summary.agreement["observed_drg_heavier_than_codes"], 1)
        self.assertEqual(summary.agreement["unsplit_family"], 1)
        self.assertEqual(summary.agreement["drg_without_fy_weight"], 1)
        self.assertEqual(summary.sole_lift, {"J9601": 1, "N179": 2})
        # J9601 lifts 293 -> 291 (no CC left); N179 lifts 293 -> 292.
        self.assertAlmostEqual(summary.uplift_sum["J9601"], 1.3 - 0.6)
        self.assertAlmostEqual(summary.uplift_sum["N179"], 2 * (0.9 - 0.6))
        self.assertEqual(summary.confusion[("CC", "W MCC")], 1)
        self.assertEqual(summary.gain_mcc["0"], 1)
        self.assertEqual(summary.gain_mcc["0.25-0.5"], 2)   # CC -> MCC: +0.4 (twice)
        self.assertEqual(summary.gain_mcc["0.5-1"], 1)      # none -> MCC: +0.7

        rows = family_exposure_rows(summary, table)
        self.assertEqual(len(rows), 1)
        # Observed: 291 x2 (top), 292 x1 (+0.4 to 291), 293 x1 (+0.3 to 292).
        self.assertEqual(rows[0]["admissions"], 4)
        self.assertEqual(rows[0]["admissions_below_top_tier"], 2)
        self.assertAlmostEqual(float(rows[0]["exposure_weight"]), 0.4 + 0.3)
        self.assertEqual(rows[0]["drgs"], "291;292;293")
        self.assertIn(("05", "MED", "HEART FAILURE AND SHOCK"), build_drg_families(table))

if __name__ == "__main__":
    unittest.main()
