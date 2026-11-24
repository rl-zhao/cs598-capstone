import unittest

import tempfile
from pathlib import Path

from data.icd10_analysis import MsDrg, build_drg_families, drg_family, severity_tier
from data.llm_dataset import (
    Candidate,
    build_candidates,
    load_v43_groupable,
    note_mentions_codes,
    reference_tier,
    select_sample,
    stratum_of,
)
from evaluation.code_validation import HEADER, UNKNOWN, VALID, CodeValidator, extract_coding, load_order_file


CC_MCC = {"E43": "MCC", "N179": "CC", "I462": "MCC", "E871": "CC"}


def drg(code, title, weight, mdc="05", drg_type="MED"):
    return MsDrg(code, mdc, drg_type, title, weight, severity_tier(title))


MS_DRGS = {
    item.drg: item
    for item in [
        drg("280", "ACUTE MYOCARDIAL INFARCTION, DISCHARGED ALIVE WITH MCC", 1.6),
        drg("281", "ACUTE MYOCARDIAL INFARCTION, DISCHARGED ALIVE WITH CC", 0.9),
        drg("282", "ACUTE MYOCARDIAL INFARCTION, DISCHARGED ALIVE WITHOUT CC/MCC", 0.7),
        drg("291", "HEART FAILURE AND SHOCK WITH MCC", 1.3),
        drg("292", "HEART FAILURE AND SHOCK WITHOUT MCC", 0.9),
        drg("302", "ATHEROSCLEROSIS", 0.8),
    ]
}


def write(directory, name, text):
    path = Path(directory) / name
    path.write_text(text, encoding="utf-8")
    return path


class ReferenceTierTests(unittest.TestCase):
    def tier(self, drg_code, secondaries):
        item = MS_DRGS[drg_code]
        tiers = build_drg_families(MS_DRGS).get(drg_family(item), {})
        return reference_tier(item, tiers, secondaries, CC_MCC)

    def test_reference_tier(self):
        tier = self.tier("282", ["N179", "E785"])
        self.assertEqual((tier["status"], tier["level"], tier["tier_drg"]), ("ok", "CC", "281"))
        self.assertEqual((tier["cc_mcc_codes"], tier["fragile"], tier["sole_code"]), (["N179"], True, "N179"))
        self.assertAlmostEqual(tier["one_mcc_gain"], 0.7)
        two_way = self.tier("291", ["N179"])          # CC -> W/O MCC
        self.assertEqual((two_way["tier_drg"], two_way["one_mcc_gain"]), ("292", 0.4))
        self.assertEqual(self.tier("302", ["E43"])["status"], "unsplit_family")

    def test_strata(self):
        self.assertEqual(stratum_of(self.tier("282", [])), "headroom_none")
        self.assertEqual(stratum_of(self.tier("282", ["N179"])), "headroom_cc")
        self.assertEqual(stratum_of(self.tier("282", ["E43"])), "top_fragile")
        self.assertEqual(stratum_of(self.tier("282", ["E43", "I462"])), "top_robust")
        self.assertEqual(stratum_of(self.tier("302", [])), "unsplit_control")
        self.assertIsNone(stratum_of({"status": "tier_not_in_family"}))

    def test_build_candidates_filters_and_separates_inputs(self):
        def row(hadm_id, ms_drg, secondary, text="Discharge summary text.", pool="True"):
            return {
                "hadm_id": hadm_id, "in_llm_pool": pool, "ms_drg": ms_drg,
                "ms_drg_desc": "ACUTE MYOCARDIAL INFARCTION, DISCHARGED ALIVE W/O CC/MCC", "text": text,
                "age": "70", "gender": "F", "admission_type": "URGENT", "discharge_location": "HOME",
                "los_days": "3.5", "discharge_status": "01", "principal_dx": "I214", "secondary_dx": secondary,
                "procedures": "", "apr_drg": "190", "apr_severity": "2.0", "apr_mortality": "1.0",
            }

        rows = [
            row("1", "282", "N179;E785"),
            row("2", "999", ""),
            row("3", "282", "", pool="False"),
            row("4", "282", "", text="x" * 50),
        ]
        candidates, excluded = build_candidates(rows, MS_DRGS, CC_MCC, max_note_chars=40)
        self.assertEqual(dict(excluded), {"drg_without_fy_weight": 1, "not_in_llm_pool": 1, "note_too_long": 1})
        self.assertEqual(len(candidates), 1)

        # Admissions whose MIMIC codes do not group under V43 are never sampled.
        with tempfile.TemporaryDirectory() as directory:
            grouped = Path(directory) / "grouper_output.tsv"
            rows_out = [("hadm_id", "return_code", "final_drg"), ("1", "INVALID_PDX", "000"),
                        ("2", "OK", "282"), ("3", "OK", "998")]
            grouped.write_text("".join("\t".join(row) + "\n" for row in rows_out), encoding="utf-8")
            groupable = load_v43_groupable(grouped, MS_DRGS)
        self.assertEqual(groupable, {"2"})                     # 998 has no FY weight
        _, excluded_v43 = build_candidates(rows, MS_DRGS, CC_MCC, max_note_chars=40, v43_groupable=groupable)
        self.assertEqual(excluded_v43["reference_not_groupable_v43"], 2)
        candidate = candidates[0]
        self.assertEqual(candidate.stratum, "headroom_cc")
        self.assertEqual(candidate.model_input["admission_type"], "URGENT")
        self.assertEqual(candidate.model_input["discharge_disposition"], "HOME")
        self.assertEqual(set(candidate.model_input), {
            "age", "sex", "admission_type", "length_of_stay_days", "discharge_disposition", "discharge_summary",
        })
        self.assertEqual(candidate.reference["reference_tier"]["tier_drg"], "281")
        self.assertFalse(candidate.reference["tier_matches_observed"])


class SampleTests(unittest.TestCase):
    def test_round_robin_order_and_family_cap(self):
        candidates = [
            Candidate(str(index), stratum, ("05", "MED", f"F{index % family_count}"), {}, {})
            for stratum, count, family_count in [("headroom_none", 6, 1), ("top_robust", 6, 6)]
            for index in range(count)
        ]
        # Distinct ids across strata.
        for offset, candidate in enumerate(candidates):
            candidate.hadm_id = str(offset)
        sample = select_sample(candidates, per_stratum=3, family_cap=2, seed=1)
        self.assertEqual([item.stratum for item in sample], ["headroom_none", "top_robust"] * 2 + ["top_robust"])
        self.assertEqual(sample, select_sample(candidates, per_stratum=3, family_cap=2, seed=1))

    def test_note_mentions_codes(self):
        text = "Endocarditis (ICD10: I33.0), AKI N179. Hx E11."
        self.assertEqual(note_mentions_codes(text, ["I330", "N179", "E11", "E43"]), ["I330", "N179"])


class ValidationTests(unittest.TestCase):
    def test_order_file_and_validation(self):
        lines = [
            "00001 A00     0 Cholera" + " " * 54 + "Cholera",
            "00002 A000    1 Cholera due to Vibrio cholerae 01" + " " * 29 + "Cholera due to Vibrio cholerae 01",
            "00003 N179    1 Acute kidney failure, unspecified" + " " * 28 + "Acute kidney failure, unspecified",
        ]
        with tempfile.TemporaryDirectory() as directory:
            cm = load_order_file(write(directory, "order.txt", "\n".join(lines) + "\n"))
        self.assertEqual(cm["A000"], (True, "Cholera due to Vibrio cholerae 01"))
        self.assertFalse(cm["A00"][0])

        validator = CodeValidator(cm, {"0DTJ4ZZ": (True, "Resection of appendix")})
        coding = extract_coding({
            "principal_diagnosis": {"code": "A00.0"},
            "secondary_diagnoses": [{"code": "n17.9"}, {"code": "A000"}, {"code": "A00"}, {"code": "Z99.999"}],
            "procedures": [{"code": "0DTJ4ZZ"}],
            "uncertain_codes": [{"code": "E43", "reason": "no albumin"}],
        })
        self.assertEqual(coding.principal, "A000")
        self.assertEqual(coding.secondaries, ("N179", "A00", "Z99999"))
        self.assertEqual(coding.uncertain, ("E43",))
        statuses = [validator.check(code, "cm") for code in (coding.principal, *coding.secondaries)]
        self.assertEqual(statuses, [VALID, VALID, HEADER, UNKNOWN])
        self.assertEqual(validator.check("0DTJ4ZZ", "pcs"), VALID)

        broken = extract_coding({"secondary_diagnoses": {"code": "A000"}})
        self.assertIn("missing principal_diagnosis.code", broken.schema_errors)
        self.assertIn("secondary_diagnoses is not a list", broken.schema_errors)
        self.assertEqual(extract_coding(None).schema_errors, ("response is not a JSON object",))


if __name__ == "__main__":
    unittest.main()
