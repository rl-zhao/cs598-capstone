"""Validate generated ICD-10-CM / ICD-10-PCS codes against a fiscal-year code set.

ICD-10-CM codes are checked against the CMS order file (``icd10cm_order_YYYY.txt``),
which flags each code as billable (a complete code) or a header (a category that
needs more characters).  No FY 2026 ICD-10-PCS order file is in the repository yet,
so callers pass an empty PCS table; procedure validity is left to the CMS grouper.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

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
