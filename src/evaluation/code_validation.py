"""Validate generated ICD-10-CM / ICD-10-PCS codes against a fiscal-year code set.

ICD-10-CM codes are checked against the CMS order file (``icd10cm_order_YYYY.txt``),
which flags each code as billable (a complete code) or a header (a category that
needs more characters).  ICD-10-PCS codes are checked against a CMS PCS order
file when one is available; otherwise against MIMIC-IV's ``d_icd_procedures``,
which only covers the code years MIMIC was coded in, so a newer valid code is
reported as "unknown" rather than "invalid".
"""

from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from data.icd10_analysis import normalize_code


VALID, HEADER, UNKNOWN = "valid", "not_billable", "unknown"


def load_order_file(path: Path) -> dict[str, tuple[bool, str]]:
    """Load a CMS ICD-10 order file as ``{code: (billable, long description)}``.

    Fixed-width layout: order number (cols 1-5), code (7-13), billable flag (15),
    short description (17-76), long description (78-).
    """
    codes: dict[str, tuple[bool, str]] = {}
    with path.open(encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            if len(line) < 16:
                continue
            code = line[6:13].strip()
            if code:
                codes[code] = (line[14] == "1", line[77:].strip())
    if not codes:
        raise ValueError(f"{path}: no codes found")
    return codes


def load_mimic_pcs(path: Path) -> dict[str, tuple[bool, str]]:
    """ICD-10-PCS codes from MIMIC-IV ``d_icd_procedures`` (all complete 7-character codes)."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        return {
            row["icd_code"].strip(): (len(row["icd_code"].strip()) == 7, row["long_title"])
            for row in csv.DictReader(handle)
            if row["icd_version"] == "10"
        }


@dataclass
class CodeValidator:
    cm: Mapping[str, tuple[bool, str]]
    pcs: Mapping[str, tuple[bool, str]]
    pcs_source: str = ""

    def check(self, code: str, system: str) -> str:
        table = self.cm if system == "cm" else self.pcs
        entry = table.get(normalize_code(code))
        if entry is None:
            return UNKNOWN
        return VALID if entry[0] else HEADER

    def summarize(self, codes: Iterable[str], system: str) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {VALID: [], HEADER: [], UNKNOWN: []}
        for code in codes:
            result[self.check(code, system)].append(normalize_code(code))
        return result


@dataclass(frozen=True)
class GeneratedCoding:
    principal: str
    secondaries: tuple[str, ...]
    procedures: tuple[str, ...]
    uncertain: tuple[str, ...]
    schema_errors: tuple[str, ...]


def _code_of(item: object) -> str:
    if isinstance(item, Mapping):
        return normalize_code(str(item.get("code") or ""))
    return ""


def extract_coding(parsed: Mapping[str, object] | None) -> GeneratedCoding:
    """Pull the codes out of a model response in the ``lumen_client`` schema.

    Duplicate codes are dropped; a secondary that repeats the principal is ignored.
    """
    errors: list[str] = []
    if not isinstance(parsed, Mapping):
        return GeneratedCoding("", (), (), (), ("response is not a JSON object",))

    principal = _code_of(parsed.get("principal_diagnosis"))
    if not principal:
        errors.append("missing principal_diagnosis.code")

    def codes(key: str) -> tuple[str, ...]:
        items = parsed.get(key, [])
        if not isinstance(items, list):
            errors.append(f"{key} is not a list")
            return ()
        seen: dict[str, None] = {}
        for item in items:
            code = _code_of(item)
            if code:
                seen.setdefault(code, None)
            else:
                errors.append(f"{key} item without a code")
        return tuple(seen)

    secondaries = tuple(code for code in codes("secondary_diagnoses") if code != principal)
    return GeneratedCoding(principal, secondaries, codes("procedures"), codes("uncertain_codes"), tuple(errors))


def validate_coding(coding: GeneratedCoding, validator: CodeValidator) -> dict[str, object]:
    """Code-set validity of a generated coding (uncertain codes are not graded)."""
    diagnoses = ([coding.principal] if coding.principal else []) + list(coding.secondaries)
    cm = validator.summarize(diagnoses, "cm")
    pcs = validator.summarize(coding.procedures, "pcs")
    return {
        "principal_status": validator.check(coding.principal, "cm") if coding.principal else None,
        "invalid_cm": cm[UNKNOWN],
        "not_billable_cm": cm[HEADER],
        "unknown_pcs": pcs[UNKNOWN],
        "not_billable_pcs": pcs[HEADER],
        "valid_share": (
            (len(cm[VALID]) + len(pcs[VALID])) / (len(diagnoses) + len(coding.procedures))
            if diagnoses or coding.procedures else None
        ),
        "schema_errors": list(coding.schema_errors),
    }
