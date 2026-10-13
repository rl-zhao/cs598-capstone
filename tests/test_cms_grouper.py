import csv
import math
import tempfile
import unittest
from pathlib import Path

from grouper.cms import descriptive_statistics, prepare_claims, weight_bins


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


class CmsGrouperTests(unittest.TestCase):
    def test_descriptive_statistics_reports_population_and_sample_variance(self) -> None:
        result = descriptive_statistics([1.0, 2.0, 3.0, 4.0])

        self.assertEqual(result["n"], 4)
        self.assertEqual(result["minimum"], 1.0)
        self.assertEqual(result["maximum"], 4.0)
        self.assertEqual(result["range"], 3.0)
        self.assertEqual(result["mean"], 2.5)
        self.assertEqual(result["median"], 2.5)
        self.assertAlmostEqual(float(result["population_variance"]), 1.25)
        self.assertAlmostEqual(float(result["sample_variance"]), 5 / 3)

    def test_weight_bins_are_exclusive_at_upper_edges(self) -> None:
        rows = weight_bins([0.499, 0.5, 1.0, 20.0, 28.0])
        counts = {row["bin"]: row["count"] for row in rows}

        self.assertEqual(counts["0–0.5"], 1)
        self.assertEqual(counts["0.5–1"], 1)
        self.assertEqual(counts["1–1.5"], 1)
        self.assertEqual(counts["20+"], 2)
        self.assertTrue(math.isclose(sum(float(row["share"]) for row in rows), 1.0))

    def test_prepare_claims_uses_processed_cohort(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            temp_path = Path(directory)
            admissions = temp_path / "admissions.csv"
            diagnoses = temp_path / "diagnoses.csv"
            procedures = temp_path / "procedures.csv"
            output = temp_path / "derived" / "claims.tsv"
            _write_csv(
                admissions,
                ["hadm_id", "in_cohort", "age", "gender", "discharge_status", "principal_dx", "ms_drg"],
                [
                    {"hadm_id": "synthetic-1", "in_cohort": "True", "age": 65, "gender": "F", "discharge_status": 1, "principal_dx": "I50.9", "ms_drg": 291},
                    {"hadm_id": "synthetic-2", "in_cohort": "False", "age": 55, "gender": "M", "discharge_status": 1, "principal_dx": "J18.9", "ms_drg": 193},
                ],
            )
            _write_csv(
                diagnoses,
                ["hadm_id", "seq_num", "icd10_cm", "is_principal"],
                [
                    {"hadm_id": "synthetic-1", "seq_num": 1, "icd10_cm": "I50.9", "is_principal": "True"},
                    {"hadm_id": "synthetic-1", "seq_num": 2, "icd10_cm": "N17.9", "is_principal": "False"},
                ],
            )
            _write_csv(
                procedures,
                ["hadm_id", "seq_num", "icd10_pcs"],
                [{"hadm_id": "synthetic-1", "seq_num": 1, "icd10_pcs": "5A1D70Z"}],
            )

            counts = prepare_claims(admissions, diagnoses, procedures, output)

            self.assertEqual(
                counts,
                {
                    "claims": 1,
                    "claims_missing_discharge_status": 0,
                    "secondary_diagnoses": 1,
                    "procedures": 1,
                },
            )
            with output.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle, delimiter="\t"))
            self.assertEqual(
                rows,
                [
                    {
                        "hadm_id": "synthetic-1",
                        "age": "65",
                        "sex": "F",
                        "discharge_status": "1",
                        "principal_dx": "I509",
                        "secondary_dxes": "N179",
                        "procedures": "5A1D70Z",
                    }
                ],
            )


if __name__ == "__main__":
    unittest.main()
