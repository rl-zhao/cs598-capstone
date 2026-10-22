"""Aggregate ICD-10-CM similarity analysis for MIMIC-IV.

The module intentionally uses only the Python standard library.  It produces
code-level aggregates and never writes admission identifiers or note text.

The cohort comes from the processing notebook
(``notebooks/cohort.ipynb``): admissions coded
entirely in ICD-10, adult, with a discharge note, a principal diagnosis and
exactly one observed MS-DRG.  MS-DRG relative weights come from a CMS IPPS
Table 5 workbook.
"""

from __future__ import annotations

import csv
import gzip
import html
import json
import math
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Sequence


STOPWORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "due",
    "for",
    "from",
    "in",
    "of",
    "or",
    "other",
    "the",
    "to",
}

# These words are screening cues, not proof that one diagnosis is more severe.
CLINICAL_MODIFIERS = {
    "acute",
    "chronic",
    "coma",
    "complication",
    "complications",
    "failure",
    "gangrene",
    "hemorrhage",
    "malignant",
    "metastatic",
    "necrosis",
    "obstruction",
    "perforation",
    "sepsis",
    "severe",
    "shock",
    "status",
    "unspecified",
    "with",
    "without",
}


class EmptyCohortError(ValueError):
    """Raised when the cohort files contain no usable admissions."""


@dataclass
class CodeStats:
    description: str
    occurrence_count: int = 0
    principal_count: int = 0
    secondary_count: int = 0
    hcfa_drgs: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class MsDrg:
    drg: str
    mdc: str
    drg_type: str
    title: str
    weight: float | None
    severity_tier: str


@dataclass(frozen=True)
class PairCandidate:
    code_a: str
    code_b: str
    description_a: str
    description_b: str
    category: str
    lexical_similarity: float
    code_similarity: float
    review_priority: float
    principal_count_a: int
    principal_count_b: int
    modal_drg_a: str
    modal_drg_b: str
    drg_jaccard: float
    modifiers_only_a: str
    modifiers_only_b: str
    weight_a: float | None = None
    weight_b: float | None = None
    severity_tier_a: str = ""
    severity_tier_b: str = ""

    @property
    def weight_delta(self) -> float | None:
        """Modal MS-DRG weight of ``code_b`` minus that of ``code_a``."""
        if self.weight_a is None or self.weight_b is None:
            return None
        return self.weight_b - self.weight_a


@dataclass(frozen=True)
class CrossCategoryAssociation:
    principal_code: str
    secondary_code: str
    cooccurrence_count: int
    principal_count: int
    secondary_admission_count: int  # admissions where the code is a non-principal diagnosis
    confidence: float
    reverse_confidence: float
    lift: float
    pointwise_mutual_information: float
    association_score: float


class UnionFind:
    def __init__(self, values: Iterable[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        root = value
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[value] != value:
            parent = self.parent[value]
            self.parent[value] = root
            value = parent
        return root

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[max(left_root, right_root)] = min(left_root, right_root)


def open_csv(path: Path) -> Iterator[dict[str, str]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def normalize_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def display_code(code: str) -> str:
    normalized = normalize_code(code)
    return normalized if len(normalized) <= 3 else f"{normalized[:3]}.{normalized[3:]}"


def tokenize_description(description: str) -> frozenset[str]:
    tokens = re.findall(r"[a-z0-9]+", description.lower())
    return frozenset(token for token in tokens if token not in STOPWORDS and len(token) > 1)


def jaccard(left: set[str] | frozenset[str], right: set[str] | frozenset[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 1.0


def code_similarity(left: str, right: str) -> float:
    left = normalize_code(left)
    right = normalize_code(right)
    common = 0
    for a, b in zip(left, right):
        if a != b:
            break
        common += 1
    return common / max(len(left), len(right))


def modal_value(counter: Counter[str]) -> str:
    if not counter:
        return ""
    return sorted(counter.items(), key=lambda item: (-item[1], item[0]))[0][0]


def entropy(counter: Counter[str]) -> float:
    total = sum(counter.values())
    if total == 0:
        return 0.0
    return -sum((count / total) * math.log2(count / total) for count in counter.values())


def load_descriptions(path: Path) -> dict[str, str]:
    descriptions: dict[str, str] = {}
    for row in open_csv(path):
        if row["icd_version"] == "10":
            descriptions[normalize_code(row["icd_code"])] = row["long_title"].strip()
    return descriptions


def normalize_drg(code: str | None) -> str:
    """Zero-pad an MS-DRG code to three digits ("65" and "065" both become "065")."""
    code = (code or "").strip()
    if code.endswith(".0") and code[:-2].isdigit():
        code = code[:-2]
    return code.zfill(3) if code.isdigit() else code


def load_cohort(admissions_path: Path) -> dict[str, str]:
    """Return ``{hadm_id: ms_drg}`` for rows of the notebook's admissions.csv with in_cohort True."""
    cohort: dict[str, str] = {}
    for row in open_csv(admissions_path):
        if row["in_cohort"].strip().lower() == "true":
            cohort[row["hadm_id"].strip()] = normalize_drg(row["ms_drg"])
    return cohort


def load_drg_descriptions(admissions_path: Path, cohort: Mapping[str, str]) -> Counter[tuple[str, str]]:
    """Count cohort admissions per (MS-DRG, MIMIC DRG description)."""
    counts: Counter[tuple[str, str]] = Counter()
    for row in open_csv(admissions_path):
        hadm_id = row["hadm_id"].strip()
        if hadm_id in cohort:
            counts[(cohort[hadm_id], row.get("ms_drg_desc", "").strip())] += 1
    return counts


def iter_cohort_diagnoses(
    diagnoses_path: Path,
    cohort: Mapping[str, str],
) -> Iterator[tuple[str, int, str]]:
    """Yield ``(hadm_id, seq_num, code)`` for cohort rows of the notebook's diagnoses.csv.

    The notebook writes ICD-10-CM codes only for admissions coded entirely in
    ICD-10, so no per-row version filter is needed.
    """
    for row in open_csv(diagnoses_path):
        hadm_id = row["hadm_id"].strip()
        if hadm_id not in cohort:
            continue
        code = normalize_code(row["icd10_cm"])
        if code:
            yield hadm_id, int(row["seq_num"]), code


def _xlsx_column_index(reference: str) -> int:
    index = 0
    for letter in re.match(r"[A-Z]+", reference).group():
        index = index * 26 + ord(letter) - 64
    return index - 1


def read_xlsx_rows(path: Path) -> list[list[str]]:
    """Read the first worksheet of an .xlsx file as rows of strings, without openpyxl."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for item in ET.fromstring(archive.read("xl/sharedStrings.xml")):
                shared.append("".join(node.text or "" for node in item.iter(f"{ns}t")))
        sheets = sorted(
            (name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)),
            key=lambda name: int(re.search(r"\d+", name).group()),
        )
        if not sheets:
            raise ValueError(f"{path} has no worksheets")
        sheet = ET.fromstring(archive.read(sheets[0]))
    rows: list[list[str]] = []
    for row in sheet.iter(f"{ns}row"):
        values: dict[int, str] = {}
        for cell in row.iter(f"{ns}c"):
            kind = cell.get("t")
            if kind == "inlineStr":
                text = "".join(node.text or "" for node in cell.iter(f"{ns}t"))
            else:
                value = cell.find(f"{ns}v")
                text = "" if value is None or value.text is None else value.text
                if kind == "s" and text:
                    text = shared[int(text)]
            values[_xlsx_column_index(cell.get("r"))] = text
        if values:
            rows.append([values.get(index, "") for index in range(max(values) + 1)])
    return rows


SEVERITY_PATTERN = re.compile(
    r"\b(WITHOUT CC/MCC|WITHOUT CC OR MCC|WITHOUT MCC|WITH CC/MCC|WITH CC OR MCC|WITH MCC|AND MCC|WITH CC)\b"
)
SEVERITY_TIERS = {
    "WITHOUT CC/MCC": "W/O CC/MCC",
    "WITHOUT CC OR MCC": "W/O CC/MCC",
    "WITHOUT MCC": "W/O MCC",
    "WITH CC/MCC": "W CC/MCC",
    "WITH CC OR MCC": "W CC/MCC",
    "WITH MCC": "W MCC",
    "AND MCC": "W MCC",
    "WITH CC": "W CC",
}


def _normalize_drg_title(title: str) -> str:
    text = f" {title.upper()} ".replace(" W/O ", " WITHOUT ").replace(" W ", " WITH ")
    return re.sub(r"\s+", " ", text).strip()


def severity_tier(title: str) -> str:
    """Severity split named in an MS-DRG title (last CC/MCC phrase wins), or "none"."""
    matches = SEVERITY_PATTERN.findall(_normalize_drg_title(title))
    return SEVERITY_TIERS[matches[-1]] if matches else "none"


def drg_family_stem(title: str) -> str:
    """MS-DRG title without its severity split.

    Everything from the last CC/MCC phrase onward is dropped, so "X WITH MCC OR
    TOTAL ANKLE REPLACEMENT" and "X WITHOUT MCC" share the stem "X".  Titles
    without a split are returned whole.
    """
    text = _normalize_drg_title(title)
    matches = list(SEVERITY_PATTERN.finditer(text))
    return text[: matches[-1].start()].strip() if matches else text


def drg_family(item: MsDrg) -> tuple[str, str, str]:
    """Family key: same MDC, same TYPE and same title stem differ only in severity split."""
    return item.mdc, item.drg_type, drg_family_stem(item.title)


def _parse_weight(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def load_ms_drg_table(path: Path) -> tuple[dict[str, MsDrg], dict[str, object]]:
    """Load a CMS IPPS Table 5 workbook into ``{drg: MsDrg}`` plus provenance."""
    rows = read_xlsx_rows(path)
    header_index = next(
        (index for index, row in enumerate(rows) if row and row[0].strip().upper() == "MS-DRG"),
        None,
    )
    if header_index is None:
        raise ValueError(f"{path}: no header row starting with 'MS-DRG'")
    header = [cell.strip().lower() for cell in rows[header_index]]

    def column(*needles: str) -> int:
        for index, name in enumerate(header):
            if all(needle in name for needle in needles):
                return index
        raise ValueError(f"{path}: no column matching {needles}")

    # FY 2026 caps weight decreases at 10%; the capped weight is the one used for payment.
    try:
        weight_column = column("weights", "cap applied")
    except ValueError:
        weight_column = column("weight")
    mdc_column, type_column, title_column = column("mdc"), column("type"), column("title")

    table: dict[str, MsDrg] = {}
    for row in rows[header_index + 1 :]:
        row = row + [""] * (len(header) - len(row))
        drg = normalize_drg(row[0])
        if not drg:
            continue
        title = row[title_column].strip()
        table[drg] = MsDrg(
            drg=drg,
            mdc=row[mdc_column].strip(),
            drg_type=row[type_column].strip(),
            title=title,
            weight=_parse_weight(row[weight_column]),
            severity_tier=severity_tier(title),
        )
    banner = " ".join(" ".join(row) for row in rows[: header_index + 1])
    fiscal_year = re.search(r"FY\s*(\d{4})", banner)
    info = {
        "file": path.name,
        "fiscal_year": int(fiscal_year.group(1)) if fiscal_year else None,
        "weight_column": rows[header_index][weight_column].strip(),
        "drgs": len(table),
        "drgs_with_weight": sum(item.weight is not None for item in table.values()),
    }
    return table, info


def drg_title_tokens(title: str) -> frozenset[str]:
    text = f" {title.upper()} ".replace("W/O", " WITHOUT ").replace("&", " AND ")
    return frozenset(re.findall(r"[A-Z0-9]+", re.sub(r"\bW\b", "WITH", text)))


def summarize_drg_join(
    cohort: Mapping[str, str],
    ms_drgs: Mapping[str, MsDrg],
    drg_descriptions: Mapping[tuple[str, str], int] | None = None,
    drift_threshold: float = 0.5,
) -> dict[str, object]:
    """Aggregate match statistics between cohort MS-DRGs and the CMS table."""
    by_drg = Counter(cohort.values())
    unmatched = {drg: count for drg, count in by_drg.items() if drg not in ms_drgs}
    summary: dict[str, object] = {
        "cohort_admissions": len(cohort),
        "distinct_cohort_drgs": len(by_drg),
        "admissions_matched_with_weight": sum(
            count for drg, count in by_drg.items() if drg_weight(ms_drgs, drg) is not None
        ),
        "admissions_matched_without_weight": sum(
            count for drg, count in by_drg.items() if drg in ms_drgs and ms_drgs[drg].weight is None
        ),
        "admissions_unmatched": sum(unmatched.values()),
        "distinct_unmatched_drgs": len(unmatched),
        "unmatched_drgs": dict(sorted(unmatched.items(), key=lambda item: (-item[1], item[0]))),
    }
    if drg_descriptions is not None:
        # MIMIC spans several grouper years; count admissions whose MIMIC DRG title no longer
        # resembles the table's title for the same DRG number.
        summary["admissions_title_drift"] = sum(
            count
            for (drg, description), count in drg_descriptions.items()
            if drg in ms_drgs
            and jaccard(drg_title_tokens(description), drg_title_tokens(ms_drgs[drg].title)) < drift_threshold
        )
        summary["title_drift_jaccard_threshold"] = drift_threshold
    return summary


def drg_weight(ms_drgs: Mapping[str, MsDrg], drg: str) -> float | None:
    item = ms_drgs.get(drg)
    return item.weight if item else None


def mean_drg_weight(counter: Mapping[str, int], ms_drgs: Mapping[str, MsDrg]) -> float | None:
    """Admission-weighted mean MS-DRG weight over the DRGs that have a table weight."""
    weighted = [
        (ms_drgs[drg].weight, count)
        for drg, count in counter.items()
        if drg_weight(ms_drgs, drg) is not None
    ]
    total = sum(count for _, count in weighted)
    return sum(weight * count for weight, count in weighted) / total if total else None


def aggregate_diagnoses(
    rows: Iterable[tuple[str, int, str]],
    descriptions: Mapping[str, str],
    drg_by_hadm: Mapping[str, str],
) -> tuple[dict[str, CodeStats], dict[str, int]]:
    stats: dict[str, CodeStats] = {}
    counters = Counter()
    seen_hadm: set[str] = set()

    for hadm_id, seq_num, code in rows:
        seen_hadm.add(hadm_id)
        counters["icd10_rows"] += 1
        code_stats = stats.setdefault(code, CodeStats(descriptions.get(code, "")))
        code_stats.occurrence_count += 1
        if seq_num == 1:
            counters["principal_rows"] += 1
            code_stats.principal_count += 1
            drg = drg_by_hadm.get(hadm_id)
            if drg:
                code_stats.hcfa_drgs[drg] += 1
        else:
            code_stats.secondary_count += 1

    counters["admissions"] = len(seen_hadm)
    counters["unique_codes"] = len(stats)
    counters["principal_codes"] = sum(item.principal_count > 0 for item in stats.values())
    return stats, dict(counters)


def _pair_metrics(
    code_a: str,
    code_b: str,
    stats: Mapping[str, CodeStats],
) -> tuple[float, float, set[str], set[str], float, str, str]:
    tokens_a = tokenize_description(stats[code_a].description)
    tokens_b = tokenize_description(stats[code_b].description)
    lexical = jaccard(tokens_a, tokens_b)
    structural = code_similarity(code_a, code_b)
    modifiers_a = (tokens_a & CLINICAL_MODIFIERS) - (tokens_b & CLINICAL_MODIFIERS)
    modifiers_b = (tokens_b & CLINICAL_MODIFIERS) - (tokens_a & CLINICAL_MODIFIERS)
    drgs_a = set(stats[code_a].hcfa_drgs)
    drgs_b = set(stats[code_b].hcfa_drgs)
    drg_overlap = jaccard(drgs_a, drgs_b) if drgs_a or drgs_b else 1.0
    modal_a = modal_value(stats[code_a].hcfa_drgs)
    modal_b = modal_value(stats[code_b].hcfa_drgs)
    return lexical, structural, modifiers_a, modifiers_b, drg_overlap, modal_a, modal_b


def build_similarity_clusters(
    stats: Mapping[str, CodeStats],
    lexical_threshold: float,
) -> dict[str, str]:
    """Build connected components within three-character ICD categories."""
    by_category: dict[str, list[str]] = defaultdict(list)
    for code in stats:
        by_category[code[:3]].append(code)

    assignments: dict[str, str] = {}
    for category, codes in sorted(by_category.items()):
        ordered = sorted(codes)
        union_find = UnionFind(ordered)
        for index, code_a in enumerate(ordered):
            for code_b in ordered[index + 1 :]:
                lexical, structural, *_ = _pair_metrics(code_a, code_b, stats)
                if lexical >= lexical_threshold or (structural >= 0.8 and lexical >= 0.25):
                    union_find.union(code_a, code_b)

        components: dict[str, list[str]] = defaultdict(list)
        for code in ordered:
            components[union_find.find(code)].append(code)
        ranked = sorted(components.values(), key=lambda values: (-len(values), values[0]))
        for number, component in enumerate(ranked, start=1):
            cluster_id = f"{category}-{number:03d}"
            for code in component:
                assignments[code] = cluster_id
    return assignments


RANK_MODES = ("weight-delta", "similarity")
PAIR_SCOPES = ("family", "mdc", "all")


def pair_in_scope(modal_a: str, modal_b: str, ms_drgs: Mapping[str, MsDrg], scope: str) -> str:
    """Return "ok", "missing_weight" or "out_of_scope" for a pair of modal MS-DRGs.

    ``family``: both DRGs weighted, same MDC, TYPE and title stem (only the severity
    split differs; identical DRGs qualify).  ``mdc``: both weighted, same MDC.
    ``all``: no restriction.
    """
    if scope == "all":
        return "ok"
    if drg_weight(ms_drgs, modal_a) is None or drg_weight(ms_drgs, modal_b) is None:
        return "missing_weight"
    if scope == "mdc":
        same = ms_drgs[modal_a].mdc == ms_drgs[modal_b].mdc
    else:
        same = drg_family(ms_drgs[modal_a]) == drg_family(ms_drgs[modal_b])
    return "ok" if same else "out_of_scope"


def rank_candidate_pairs(
    stats: Mapping[str, CodeStats],
    minimum_principal_count: int,
    lexical_threshold: float,
    limit: int,
    ms_drgs: Mapping[str, MsDrg] | None = None,
    rank_by: str = "similarity",
    pair_scope: str = "all",
    diagnostics: dict[str, int] | None = None,
) -> list[PairCandidate]:
    """Rank same-category look-alike pairs.

    Codes with fewer than ``minimum_principal_count`` principal admissions are
    excluded, and ``pair_scope`` (see :func:`pair_in_scope`) restricts which
    modal-DRG combinations qualify.  ``rank_by="weight-delta"`` orders pairs by
    the absolute difference of their modal MS-DRG weights, so non-zero deltas
    come first, then zero deltas, then pairs without both weights; ties are
    broken by ``review_priority``.  ``rank_by="similarity"`` orders by
    ``review_priority`` alone.  If given, ``diagnostics`` receives pair counts.
    """
    if rank_by not in RANK_MODES:
        raise ValueError(f"rank_by must be one of {RANK_MODES}")
    if pair_scope not in PAIR_SCOPES:
        raise ValueError(f"pair_scope must be one of {PAIR_SCOPES}")
    ms_drgs = ms_drgs or {}
    counts: Counter[str] = Counter()
    by_category: dict[str, list[str]] = defaultdict(list)
    for code, item in stats.items():
        if item.principal_count >= minimum_principal_count:
            by_category[code[:3]].append(code)

    candidates: list[PairCandidate] = []
    for category, codes in by_category.items():
        ordered = sorted(codes)
        for index, code_a in enumerate(ordered):
            for code_b in ordered[index + 1 :]:
                lexical, structural, only_a, only_b, drg_overlap, modal_a, modal_b = _pair_metrics(
                    code_a, code_b, stats
                )
                if lexical < lexical_threshold:
                    continue
                modal_differs = bool(modal_a and modal_b and modal_a != modal_b)
                has_modifier_contrast = bool(only_a or only_b)
                if not (modal_differs or has_modifier_contrast):
                    continue
                counts["similar_pairs"] += 1
                status = pair_in_scope(modal_a, modal_b, ms_drgs, pair_scope)
                if status != "ok":
                    counts[f"excluded_{status}"] += 1
                    continue
                counts["qualifying_pairs"] += 1
                support = min(stats[code_a].principal_count, stats[code_b].principal_count)
                support_score = min(1.0, math.log10(support + 1) / 2.0)
                priority = (
                    0.42 * lexical
                    + 0.18 * structural
                    + 0.15 * (1.0 - drg_overlap)
                    + 0.15 * float(has_modifier_contrast)
                    + 0.10 * support_score
                )
                candidates.append(
                    PairCandidate(
                        code_a=code_a,
                        code_b=code_b,
                        description_a=stats[code_a].description,
                        description_b=stats[code_b].description,
                        category=category,
                        lexical_similarity=lexical,
                        code_similarity=structural,
                        review_priority=priority,
                        principal_count_a=stats[code_a].principal_count,
                        principal_count_b=stats[code_b].principal_count,
                        modal_drg_a=modal_a,
                        modal_drg_b=modal_b,
                        drg_jaccard=drg_overlap,
                        modifiers_only_a=";".join(sorted(only_a)),
                        modifiers_only_b=";".join(sorted(only_b)),
                        weight_a=drg_weight(ms_drgs, modal_a),
                        weight_b=drg_weight(ms_drgs, modal_b),
                        severity_tier_a=ms_drgs[modal_a].severity_tier if modal_a in ms_drgs else "",
                        severity_tier_b=ms_drgs[modal_b].severity_tier if modal_b in ms_drgs else "",
                    )
                )

    def sort_key(item: PairCandidate) -> tuple:
        tie_break = (-item.review_priority, item.category, item.code_a, item.code_b)
        if rank_by == "similarity":
            return tie_break
        delta = item.weight_delta
        return (delta is None, -abs(delta) if delta is not None else 0.0) + tie_break

    if diagnostics is not None:
        diagnostics.update(
            {
                "similar_pairs": counts["similar_pairs"],
                "excluded_missing_weight": counts["excluded_missing_weight"],
                "excluded_out_of_scope": counts["excluded_out_of_scope"],
                "qualifying_pairs": counts["qualifying_pairs"],
                "qualifying_pairs_nonzero_delta": sum(
                    1 for item in candidates if item.weight_delta not in (None, 0.0)
                ),
            }
        )
    return sorted(candidates, key=sort_key)[:limit]


def iter_icd10_admissions(
    rows: Iterable[tuple[str, int, str]],
) -> Iterator[tuple[str, str, frozenset[str]]]:
    """Yield ``(hadm_id, principal_code, secondary_codes)`` from hadm-grouped rows.

    ``secondary_codes`` holds the non-principal codes.  Rows must be grouped by
    admission (the notebook writes them sorted by hadm_id and seq_num); a
    non-contiguous reappearance raises so a differently sorted input cannot
    silently produce incorrect co-occurrence counts.  Admissions without a
    ``seq_num == 1`` code are skipped.
    """
    current_hadm = ""
    principal = ""
    codes: set[str] = set()
    completed: set[str] = set()

    def emit() -> tuple[str, str, frozenset[str]] | None:
        if current_hadm and principal:
            return current_hadm, principal, frozenset(codes - {principal})
        return None

    for hadm_id, seq_num, code in rows:
        if hadm_id != current_hadm:
            admission = emit()
            if admission is not None:
                yield admission
            if hadm_id in completed:
                raise ValueError(
                    "diagnoses input is not grouped by hadm_id; sort it before co-occurrence analysis"
                )
            if current_hadm:
                completed.add(current_hadm)
            current_hadm = hadm_id
            principal = ""
            codes = set()

        if seq_num == 1:
            principal = code
        else:
            codes.add(code)

    admission = emit()
    if admission is not None:
        yield admission


def compute_cross_category_associations(
    admissions: Iterable[tuple[str, str, frozenset[str]]],
    stats: Mapping[str, CodeStats],
    minimum_principal_count: int,
    minimum_secondary_count: int,
    minimum_pair_count: int,
) -> tuple[list[CrossCategoryAssociation], list[dict[str, object]], dict[str, int]]:
    """Calculate principal-to-secondary, cross-category association metrics.

    Every count is taken over the same scanned admissions (those with a
    principal code), which are also the denominator for support and lift.
    Secondary counts cover non-principal occurrences only.
    """
    qualifying_principals = {
        code for code, item in stats.items() if item.principal_count >= minimum_principal_count
    }
    qualifying_secondaries = {
        code for code, item in stats.items() if item.secondary_count >= minimum_secondary_count
    }
    pair_counts: Counter[tuple[str, str]] = Counter()
    principal_presence: Counter[str] = Counter()
    secondary_presence: Counter[str] = Counter()
    principal_category_counts: Counter[str] = Counter()
    secondary_category_presence: Counter[str] = Counter()
    category_pair_counts: Counter[tuple[str, str]] = Counter()
    admission_count = 0

    for _, principal, codes in admissions:
        secondaries = codes - {principal}
        admission_count += 1
        principal_presence[principal] += 1
        principal_category = principal[:3]
        principal_category_counts[principal_category] += 1
        for category in {code[:3] for code in secondaries}:
            secondary_category_presence[category] += 1
            if category != principal_category:
                category_pair_counts[(principal_category, category)] += 1

        present_eligible_secondaries = secondaries & qualifying_secondaries
        for secondary in present_eligible_secondaries:
            secondary_presence[secondary] += 1
        if principal not in qualifying_principals:
            continue
        for secondary in present_eligible_secondaries:
            if secondary[:3] != principal_category:
                pair_counts[(principal, secondary)] += 1

    associations: list[CrossCategoryAssociation] = []
    for (principal, secondary), count in pair_counts.items():
        if count < minimum_pair_count:
            continue
        principal_count = principal_presence[principal]
        secondary_count = secondary_presence[secondary]
        confidence = count / principal_count
        reverse_confidence = count / secondary_count
        lift = (count * admission_count) / (principal_count * secondary_count)
        pmi = math.log2(lift) if lift > 0 else float("-inf")
        association_score = (
            math.log10(count + 1)
            * math.log2(lift + 1)
            * math.sqrt(confidence)
        )
        associations.append(
            CrossCategoryAssociation(
                principal_code=principal,
                secondary_code=secondary,
                cooccurrence_count=count,
                principal_count=principal_count,
                secondary_admission_count=secondary_count,
                confidence=confidence,
                reverse_confidence=reverse_confidence,
                lift=lift,
                pointwise_mutual_information=pmi,
                association_score=association_score,
            )
        )

    associations.sort(
        key=lambda item: (
            -item.association_score,
            -item.cooccurrence_count,
            item.principal_code,
            item.secondary_code,
        )
    )

    category_rows: list[dict[str, object]] = []
    for (principal_category, secondary_category), count in category_pair_counts.items():
        if count < minimum_pair_count:
            continue
        principal_count = principal_category_counts[principal_category]
        secondary_count = secondary_category_presence[secondary_category]
        confidence = count / principal_count
        lift = (count * admission_count) / (principal_count * secondary_count)
        category_rows.append(
            {
                "principal_category": principal_category,
                "secondary_category": secondary_category,
                "cooccurrence_count": count,
                "principal_category_count": principal_count,
                "secondary_category_admission_count": secondary_count,
                "confidence": confidence,
                "lift": lift,
                "pointwise_mutual_information": math.log2(lift) if lift > 0 else float("-inf"),
            }
        )
    category_rows.sort(
        key=lambda row: (
            -float(row["lift"]) * math.log10(int(row["cooccurrence_count"]) + 1),
            str(row["principal_category"]),
            str(row["secondary_category"]),
        )
    )
    diagnostics = {
        "admissions_scanned": admission_count,
        "qualifying_principal_codes": len(qualifying_principals),
        "qualifying_secondary_codes": len(qualifying_secondaries),
        "raw_code_pairs": len(pair_counts),
        "reported_code_pairs": len(associations),
        "reported_category_pairs": len(category_rows),
    }
    return associations, category_rows, diagnostics


def build_cross_category_components(
    associations: Sequence[CrossCategoryAssociation],
    minimum_count: int = 25,
    minimum_lift: float = 20.0,
    minimum_confidence: float = 0.10,
) -> dict[str, tuple[str, int]]:
    """Create screening components from strong cross-category associations."""
    edges = [
        item
        for item in associations
        if item.cooccurrence_count >= minimum_count
        and item.lift >= minimum_lift
        and item.confidence >= minimum_confidence
    ]
    nodes = {code for item in edges for code in (item.principal_code, item.secondary_code)}
    union_find = UnionFind(nodes)
    for item in edges:
        union_find.union(item.principal_code, item.secondary_code)
    components: dict[str, list[str]] = defaultdict(list)
    for code in nodes:
        components[union_find.find(code)].append(code)
    ordered = sorted(components.values(), key=lambda values: (-len(values), min(values)))
    result: dict[str, tuple[str, int]] = {}
    for index, component in enumerate(ordered, start=1):
        component_id = f"XC-{index:04d}"
        for code in component:
            result[code] = (component_id, len(component))
    return result


CC_MCC_CODE_PATTERN = re.compile(r"^([A-Z][0-9][0-9A-Z](?:\.[0-9A-Z]{1,4})?)\t")


def load_cc_mcc_list(path: Path) -> tuple[dict[str, str], dict[str, object]]:
    """Load a CMS Table 6I/6J text file (``code<TAB>description`` lines) as ``{code: description}``."""
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    codes: dict[str, str] = {}
    for line in lines:
        match = CC_MCC_CODE_PATTERN.match(line)
        if match:
            codes[normalize_code(match.group(1))] = line[match.end():].strip()
    fiscal_year = re.search(r"FY\s*(\d{4})", path.name + " " + " ".join(lines[:3]))
    info = {
        "file": path.name,
        "title": lines[0].strip() if lines else "",
        "fiscal_year": int(fiscal_year.group(1)) if fiscal_year else None,
        "codes": len(codes),
    }
    return codes, info


def load_cc_mcc(mcc_path: Path, cc_path: Path) -> tuple[dict[str, str], dict[str, object]]:
    """Return ``{code: "MCC" | "CC"}`` from the complete MCC (6I) and CC (6J) lists."""
    mcc, mcc_info = load_cc_mcc_list(mcc_path)
    cc, cc_info = load_cc_mcc_list(cc_path)
    designation = {code: "CC" for code in cc}
    designation.update({code: "MCC" for code in mcc})
    return designation, {
        "mcc_list": mcc_info,
        "cc_list": cc_info,
        "codes_on_both_lists": len(set(mcc) & set(cc)),
        "cc_exclusions_applied": False,
    }


SEVERITY_LEVELS = ("MCC", "CC", "none")
TIER_PREFERENCES = {
    "MCC": ("W MCC", "W CC/MCC"),
    "CC": ("W CC", "W CC/MCC", "W/O MCC"),
    "none": ("W/O CC/MCC", "W/O MCC"),
}


@dataclass(frozen=True)
class AdmissionSeverity:
    n_mcc: int
    n_cc: int
    level: str  # "MCC", "CC" or "none"
    fragile: bool  # the level rests on exactly one code
    sole_code: str  # that code when fragile, else ""


def admission_severity(secondaries: Iterable[str], cc_mcc: Mapping[str, str]) -> AdmissionSeverity:
    """Severity level implied by the secondary diagnoses (no CC exclusions applied)."""
    mccs = sorted(code for code in secondaries if cc_mcc.get(code) == "MCC")
    ccs = sorted(code for code in secondaries if cc_mcc.get(code) == "CC")
    if mccs:
        level, fragile, sole = "MCC", len(mccs) == 1, mccs[0]
    elif ccs:
        level, fragile, sole = "CC", len(ccs) == 1, ccs[0]
    else:
        level, fragile, sole = "none", False, ""
    return AdmissionSeverity(len(mccs), len(ccs), level, fragile, sole if fragile else "")


def build_drg_families(ms_drgs: Mapping[str, MsDrg]) -> dict[tuple[str, str, str], dict[str, MsDrg]]:
    """Group weighted MS-DRGs into families, keyed by family, then by severity tier."""
    families: dict[tuple[str, str, str], dict[str, MsDrg]] = defaultdict(dict)
    for item in ms_drgs.values():
        if item.weight is not None:
            families[drg_family(item)][item.severity_tier] = item
    return dict(families)


def is_split_family(tiers: Mapping[str, MsDrg]) -> bool:
    return any(tier != "none" for tier in tiers) and len(tiers) > 1


def drg_for_level(tiers: Mapping[str, MsDrg], level: str) -> MsDrg | None:
    """The family member an admission with this severity level would group to."""
    for tier in TIER_PREFERENCES[level]:
        if tier in tiers:
            return tiers[tier]
    return None


def next_tier_up(tiers: Mapping[str, MsDrg], current: MsDrg) -> MsDrg | None:
    """The lowest-weighted family member that outweighs ``current``."""
    higher = [item for item in tiers.values() if item.weight > current.weight]
    return min(higher, key=lambda item: item.weight) if higher else None


GAIN_BINS = (
    ("0", 0.0, 0.0),
    ("0-0.25", 0.0, 0.25),
    ("0.25-0.5", 0.25, 0.5),
    ("0.5-1", 0.5, 1.0),
    ("1-2", 1.0, 2.0),
    ("2-4", 2.0, 4.0),
    ("4+", 4.0, math.inf),
)


def gain_bin(gain: float) -> str:
    if gain <= 1e-9:
        return "0"
    for label, lower, upper in GAIN_BINS[1:]:
        if lower < gain <= upper:
            return label
    return GAIN_BINS[-1][0]


@dataclass
class SeveritySummary:
    level_fragile: Counter[tuple[str, bool]] = field(default_factory=Counter)
    confusion: Counter[tuple[str, str]] = field(default_factory=Counter)
    agreement: Counter[str] = field(default_factory=Counter)
    sole_lift: Counter[str] = field(default_factory=Counter)
    uplift_sum: Counter[str] = field(default_factory=Counter)
    uplift_n: Counter[str] = field(default_factory=Counter)
    family_drg_counts: dict[tuple[str, str, str], Counter[str]] = field(default_factory=dict)
    gain_mcc: Counter[str] = field(default_factory=Counter)
    gain_cc: Counter[str] = field(default_factory=Counter)
    admissions: int = 0
    admissions_with_rare_code: int = 0
    secondary_count_histogram: Counter[str] = field(default_factory=Counter)


def summarize_severity(
    admissions: Iterable[tuple[str, str, frozenset[str]]],
    drg_by_hadm: Mapping[str, str],
    ms_drgs: Mapping[str, MsDrg],
    cc_mcc: Mapping[str, str],
    rare_codes: frozenset[str] | set[str] = frozenset(),
) -> SeveritySummary:
    """Aggregate CC/MCC severity, tier agreement and weight-uplift measures over admissions."""
    families = build_drg_families(ms_drgs)
    summary = SeveritySummary()
    for hadm_id, principal, codes in admissions:
        secondaries = codes - {principal}
        summary.admissions += 1
        if rare_codes and (principal in rare_codes or secondaries & rare_codes):
            summary.admissions_with_rare_code += 1
        severity = admission_severity(secondaries, cc_mcc)
        summary.level_fragile[(severity.level, severity.fragile)] += 1
        n_codes = severity.n_mcc + severity.n_cc
        summary.secondary_count_histogram["10+" if n_codes >= 10 else str(n_codes)] += 1
        if severity.fragile:
            summary.sole_lift[severity.sole_code] += 1

        observed = ms_drgs.get(drg_by_hadm.get(hadm_id, ""))
        if observed is None or observed.weight is None:
            summary.agreement["drg_without_fy_weight"] += 1
            continue
        tiers = families.get(drg_family(observed), {})
        if not is_split_family(tiers):
            summary.agreement["unsplit_family"] += 1
            continue
        summary.family_drg_counts.setdefault(drg_family(observed), Counter())[observed.drg] += 1

        summary.confusion[(severity.level, observed.severity_tier)] += 1
        computed = drg_for_level(tiers, severity.level)
        if computed is None:
            summary.agreement["computed_tier_not_in_family"] += 1
            continue
        if computed.drg == observed.drg:
            summary.agreement["agree"] += 1
        elif computed.weight < observed.weight:
            summary.agreement["observed_drg_heavier_than_codes"] += 1
        else:
            summary.agreement["observed_drg_lighter_than_codes"] += 1

        # Weight the sole lifting code accounts for: the drop if it were removed.
        if severity.fragile:
            without = "CC" if severity.level == "MCC" and severity.n_cc else "none"
            lower = drg_for_level(tiers, without)
            if lower is not None:
                summary.uplift_sum[severity.sole_code] += computed.weight - lower.weight
                summary.uplift_n[severity.sole_code] += 1

        # Potential gain if one more CC or MCC were coded.
        with_mcc = drg_for_level(tiers, "MCC")
        with_cc = drg_for_level(tiers, "MCC" if severity.level == "MCC" else "CC")
        if with_mcc is not None:
            summary.gain_mcc[gain_bin(max(0.0, with_mcc.weight - computed.weight))] += 1
        if with_cc is not None:
            summary.gain_cc[gain_bin(max(0.0, with_cc.weight - computed.weight))] += 1
    return summary


def family_exposure_rows(
    summary: SeveritySummary,
    ms_drgs: Mapping[str, MsDrg],
) -> list[dict[str, object]]:
    """Per split DRG family: admissions and weight by tier, and the one-tier-up exposure."""
    families = build_drg_families(ms_drgs)
    rows: list[dict[str, object]] = []
    for family, drg_counts in summary.family_drg_counts.items():
        tiers = families[family]
        exposure = 0.0
        below_top = 0
        for drg, count in drg_counts.items():
            up = next_tier_up(tiers, ms_drgs[drg])
            if up is not None:
                below_top += count
                exposure += count * (up.weight - ms_drgs[drg].weight)
        ordered = sorted(tiers.values(), key=lambda item: -item.weight)
        rows.append(
            {
                "mdc": family[0],
                "drg_type": family[1],
                "family": family[2],
                "drgs": ";".join(item.drg for item in ordered),
                "tiers": ";".join(item.severity_tier for item in ordered),
                "weights": ";".join(f"{item.weight:.4f}" for item in ordered),
                "admissions_by_drg": ";".join(str(drg_counts.get(item.drg, 0)) for item in ordered),
                "admissions": sum(drg_counts.values()),
                "admissions_below_top_tier": below_top,
                "exposure_weight": f"{exposure:.4f}",
                "exposure_per_admission": f"{exposure / sum(drg_counts.values()):.4f}",
            }
        )
    rows.sort(key=lambda row: (-float(row["exposure_weight"]), str(row["family"])))
    return rows


def write_csv(path: Path, fieldnames: Sequence[str], rows: Iterable[Mapping[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _svg_document(title: str, subtitle: str, body: str, width: int, height: int) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<rect width="100%" height="100%" fill="#fbfaf7"/>
<style>
text {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; fill: #18212b; }}
.title {{ font-size: 24px; font-weight: 700; }} .subtitle {{ font-size: 13px; fill: #56616c; }}
.label {{ font-size: 12px; }} .value {{ font-size: 11px; fill: #3f4a54; }}
</style>
<text x="36" y="38" class="title">{html.escape(title)}</text>
<text x="36" y="61" class="subtitle">{html.escape(subtitle)}</text>
{body}
</svg>
"""


def _axis_labels(width: int, height: int, left: int, right: int, x_label: str, y_label: str = "", y_mid: float = 0) -> str:
    parts = []
    if x_label:
        parts.append(f'<text x="{left + (width - left - right) / 2:.0f}" y="{height - 14}" text-anchor="middle" '
                     f'class="label">{html.escape(x_label)}</text>')
    if y_label:
        parts.append(f'<text x="22" y="{y_mid:.0f}" text-anchor="middle" class="label" '
                     f'transform="rotate(-90 22 {y_mid:.0f})">{html.escape(y_label)}</text>')
    return "\n".join(parts)


def write_horizontal_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    labels_and_values: Sequence[tuple[str, int]],
    x_label: str = "",
) -> None:
    width = 1100
    row_height = 27
    top = 90
    left = 315
    right = 95
    height = top + row_height * len(labels_and_values) + 45
    maximum = max((value for _, value in labels_and_values), default=1)
    usable = width - left - right
    parts: list[str] = []
    for index, (label, value) in enumerate(labels_and_values):
        y = top + index * row_height
        bar_width = usable * value / maximum
        parts.append(f'<text x="{left - 10}" y="{y + 15}" text-anchor="end" class="label">{html.escape(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{bar_width:.1f}" height="18" rx="3" fill="#417b8d"/>')
        parts.append(f'<text x="{left + bar_width + 7:.1f}" y="{y + 14}" class="value">{value:,}</text>')
    parts.append(_axis_labels(width, height, left, right, x_label))
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8", newline="\n")


def write_horizontal_float_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    labels_and_values: Sequence[tuple[str, float]],
    x_label: str = "",
    value_format: str = ".3f",
) -> None:
    width = 1100
    row_height = 27
    top = 90
    left = 390
    right = 95
    height = top + row_height * len(labels_and_values) + 45
    maximum = max((value for _, value in labels_and_values), default=1.0)
    usable = width - left - right
    parts: list[str] = []
    for index, (label, value) in enumerate(labels_and_values):
        y = top + index * row_height
        bar_width = usable * value / maximum if maximum else 0
        parts.append(f'<text x="{left - 10}" y="{y + 15}" text-anchor="end" class="label">{html.escape(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{bar_width:.1f}" height="18" rx="3" fill="#76548f"/>')
        parts.append(f'<text x="{left + bar_width + 7:.1f}" y="{y + 14}" class="value">{value:{value_format}}</text>')
    parts.append(_axis_labels(width, height, left, right, x_label))
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8", newline="\n")


def write_histogram(
    path: Path,
    title: str,
    subtitle: str,
    labels_and_values: Sequence[tuple[str, int]],
    x_label: str = "",
    y_label: str = "",
) -> None:
    width, height = 1000, 540
    left, right, top, bottom = 80, 40, 90, 95
    plot_width = width - left - right
    plot_height = height - top - bottom
    maximum = max((value for _, value in labels_and_values), default=1)
    slot = plot_width / max(len(labels_and_values), 1)
    parts = [f'<line x1="{left}" y1="{top + plot_height}" x2="{width-right}" y2="{top + plot_height}" stroke="#7b8792"/>']
    for index, (label, value) in enumerate(labels_and_values):
        x = left + index * slot + slot * 0.12
        bar_width = slot * 0.76
        bar_height = plot_height * value / maximum
        y = top + plot_height - bar_height
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_width:.1f}" height="{bar_height:.1f}" rx="3" fill="#c65f3d"/>')
        parts.append(f'<text x="{x + bar_width/2:.1f}" y="{y - 7:.1f}" text-anchor="middle" class="value">{value:,}</text>')
        parts.append(f'<text x="{x + bar_width/2:.1f}" y="{top + plot_height + 22}" text-anchor="middle" class="label">{html.escape(label)}</text>')
    parts.append(_axis_labels(width, height, left, right, x_label, y_label, top + plot_height / 2))
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8", newline="\n")


def write_stacked_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    rows: Sequence[tuple[str, Sequence[int]]],
    series: Sequence[tuple[str, str]],
) -> None:
    """Horizontal bars split into segments; ``series`` is (legend label, colour) per segment."""
    width, row_height, top, left, right = 1100, 34, 120, 220, 170
    height = top + row_height * len(rows) + 45
    maximum = max((sum(values) for _, values in rows), default=1) or 1
    usable = width - left - right
    parts: list[str] = []
    for index, (label, colour) in enumerate(series):
        x = left + index * 230
        parts.append(f'<rect x="{x}" y="78" width="14" height="14" rx="2" fill="{colour}"/>')
        parts.append(f'<text x="{x + 20}" y="90" class="label">{html.escape(label)}</text>')
    for index, (label, values) in enumerate(rows):
        y = top + index * row_height
        parts.append(f'<text x="{left - 10}" y="{y + 16}" text-anchor="end" class="label">{html.escape(label)}</text>')
        x = float(left)
        for value, (_, colour) in zip(values, series):
            segment = usable * value / maximum
            parts.append(f'<rect x="{x:.1f}" y="{y}" width="{segment:.1f}" height="22" fill="{colour}"/>')
            x += segment
        total = sum(values)
        shares = " / ".join(f"{value / total:.0%}" if total else "0%" for value in values)
        parts.append(f'<text x="{x + 7:.1f}" y="{y + 15}" class="value">{total:,} ({shares})</text>')
    parts.append(
        f'<text x="{left + usable / 2:.0f}" y="{height - 12}" text-anchor="middle" class="value">Admissions</text>'
    )
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8", newline="\n")


def write_heatmap(
    path: Path,
    title: str,
    subtitle: str,
    row_labels: Sequence[str],
    column_labels: Sequence[str],
    values: Mapping[tuple[str, str], int],
    row_axis: str,
    column_axis: str,
) -> None:
    """Count heatmap with each row shaded by its share (row-normalised)."""
    cell_width, cell_height, left, top = 130, 46, 230, 130
    width = max(1100, left + cell_width * len(column_labels) + 40)
    height = top + cell_height * len(row_labels) + 70
    parts = [
        f'<text x="{left + cell_width * len(column_labels) / 2:.0f}" y="{top - 34}" text-anchor="middle" '
        f'class="label">{html.escape(column_axis)}</text>'
    ]
    for column, label in enumerate(column_labels):
        x = left + column * cell_width + cell_width / 2
        parts.append(f'<text x="{x:.0f}" y="{top - 10}" text-anchor="middle" class="label">{html.escape(label)}</text>')
    parts.append(
        f'<text x="24" y="{top + cell_height * len(row_labels) / 2:.0f}" class="label" '
        f'transform="rotate(-90 24 {top + cell_height * len(row_labels) / 2:.0f})" text-anchor="middle">'
        f'{html.escape(row_axis)}</text>'
    )
    for row, row_label in enumerate(row_labels):
        y = top + row * cell_height
        total = sum(values.get((row_label, column), 0) for column in column_labels)
        parts.append(f'<text x="{left - 10}" y="{y + cell_height / 2 + 4:.0f}" text-anchor="end" class="label">'
                     f'{html.escape(row_label)} (n={total:,})</text>')
        for column, column_label in enumerate(column_labels):
            count = values.get((row_label, column_label), 0)
            share = count / total if total else 0.0
            x = left + column * cell_width
            parts.append(
                f'<rect x="{x}" y="{y}" width="{cell_width - 2}" height="{cell_height - 2}" '
                f'fill="#417b8d" fill-opacity="{0.06 + 0.9 * share:.3f}"/>'
            )
            colour = "#ffffff" if share > 0.55 else "#18212b"
            parts.append(
                f'<text x="{x + cell_width / 2 - 1:.0f}" y="{y + cell_height / 2 + 4:.0f}" text-anchor="middle" '
                f'class="value" style="fill:{colour}">{count:,} ({share:.0%})</text>'
            )
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8", newline="\n")


def frequency_bins(values: Iterable[int]) -> list[tuple[str, int]]:
    definitions = [
        ("1", 1, 1),
        ("2-4", 2, 4),
        ("5-9", 5, 9),
        ("10-24", 10, 24),
        ("25-49", 25, 49),
        ("50-99", 50, 99),
        ("100-249", 100, 249),
        ("250-499", 250, 499),
        ("500-999", 500, 999),
        ("1,000+", 1000, math.inf),
    ]
    counts = Counter()
    for value in values:
        for label, lower, upper in definitions:
            if lower <= value <= upper:
                counts[label] += 1
                break
    return [(label, counts[label]) for label, _, _ in definitions]


RARE_CODE_THRESHOLD = 10
OBSERVED_TIER_ORDER = ("W MCC", "W CC/MCC", "W CC", "W/O MCC", "W/O CC/MCC")


def write_severity_outputs(
    output_dir: Path,
    severity: SeveritySummary,
    stats: Mapping[str, CodeStats],
    ms_drgs: Mapping[str, MsDrg],
    cc_mcc: Mapping[str, str],
) -> dict[str, object]:
    """Write the CC/MCC CSVs and charts; return aggregate figures for metadata.json."""
    fy_note = "FY 2026 CMS lists and weights, no CC exclusions"
    total = severity.admissions or 1

    code_rows = []
    for code, item in stats.items():
        designation = cc_mcc.get(code)
        if designation is None or not item.secondary_count:
            continue
        uplift_n = severity.uplift_n[code]
        uplift = severity.uplift_sum[code]
        code_rows.append(
            {
                "code": code,
                "display_code": display_code(code),
                "description": item.description,
                "designation": designation,
                "secondary_count": item.secondary_count,
                "sole_lift_count": severity.sole_lift[code],
                "sole_lift_share": f"{severity.sole_lift[code] / item.secondary_count:.4f}",
                "uplift_admissions": uplift_n,
                "mean_weight_uplift": _format_float(uplift / uplift_n if uplift_n else None),
                "total_weight_uplift": f"{uplift:.4f}",
            }
        )
    code_rows.sort(key=lambda row: (-int(row["sole_lift_count"]), str(row["code"])))
    code_fields = [
        "code", "display_code", "description", "designation", "secondary_count", "sole_lift_count",
        "sole_lift_share", "uplift_admissions", "mean_weight_uplift", "total_weight_uplift",
    ]
    write_csv(output_dir / "cc_mcc_code_summary.csv", code_fields, code_rows)

    family_rows = family_exposure_rows(severity, ms_drgs)
    family_fields = [
        "mdc", "drg_type", "family", "drgs", "tiers", "weights", "admissions_by_drg", "admissions",
        "admissions_below_top_tier", "exposure_weight", "exposure_per_admission",
    ]
    write_csv(output_dir / "tier_uplift_by_family.csv", family_fields, family_rows)

    summary_rows: list[dict[str, object]] = []
    for level in SEVERITY_LEVELS:
        for fragile in (True, False):
            count = severity.level_fragile[(level, fragile)]
            if level == "none" and fragile:
                continue
            summary_rows.append({"section": "computed_tier", "category": level,
                                 "fragile": "yes" if fragile else "no", "admissions": count,
                                 "share": f"{count / total:.4f}"})
    for section, counter in (("gain_one_added_mcc", severity.gain_mcc), ("gain_one_added_cc", severity.gain_cc)):
        section_total = sum(counter.values()) or 1
        for label, _, _ in GAIN_BINS:
            summary_rows.append({"section": section, "category": label, "fragile": "",
                                 "admissions": counter[label], "share": f"{counter[label] / section_total:.4f}"})
    histogram_labels = [str(value) for value in range(10)] + ["10+"]
    for label in histogram_labels:
        count = severity.secondary_count_histogram[label]
        summary_rows.append({"section": "cc_mcc_codes_per_admission", "category": label, "fragile": "",
                             "admissions": count, "share": f"{count / total:.4f}"})
    for label, count in sorted(severity.agreement.items()):
        summary_rows.append({"section": "tier_agreement", "category": label, "fragile": "",
                             "admissions": count, "share": f"{count / total:.4f}"})
    write_csv(output_dir / "admission_tier_summary.csv",
              ["section", "category", "fragile", "admissions", "share"], summary_rows)

    write_csv(
        output_dir / "tier_agreement.csv",
        ["computed_tier", "observed_drg_tier", "admissions"],
        [
            {"computed_tier": level, "observed_drg_tier": tier, "admissions": severity.confusion[(level, tier)]}
            for level in SEVERITY_LEVELS
            for tier in OBSERVED_TIER_ORDER
        ],
    )

    write_stacked_bar_chart(
        output_dir / "severity_tiers.svg",
        "Cohort admissions by computed CC/MCC severity",
        f"Highest CC/MCC among secondary codes; fragile = tier rests on one code ({fy_note})",
        [
            (f"{level} tier", [severity.level_fragile[(level, True)], severity.level_fragile[(level, False)]])
            for level in SEVERITY_LEVELS
        ],
        [("Rests on one code (fragile)", "#c65f3d"), ("Two or more qualifying codes", "#417b8d")],
    )
    top_codes = [row for row in code_rows if int(row["sole_lift_count"])][:20]
    write_horizontal_bar_chart(
        output_dir / "top_sole_lift_codes.svg",
        "Secondary codes most often the sole CC/MCC lifting an admission's tier",
        f"Admissions where the code is the only MCC (or only CC); label: mean weight uplift ({fy_note})",
        [
            (
                f"{row['display_code']} {str(row['description'])[:26]} ({row['designation']}, "
                f"+{row['mean_weight_uplift'] or 'n/a'})",
                int(row["sole_lift_count"]),
            )
            for row in top_codes
        ],
        x_label="Admissions where the code is the sole tier-lifting CC/MCC",
    )
    write_horizontal_float_bar_chart(
        output_dir / "top_family_exposure.svg",
        "DRG families with the most weight exposure to one-tier upcoding",
        f"Sum of weight gain if each admission below the top tier moved up one tier ({fy_note})",
        [
            (f"MDC {row['mdc']} {str(row['family'])[:44].title()} (n={int(row['admissions']):,})",
             float(row["exposure_weight"]))
            for row in family_rows[:15]
        ],
        x_label="Exposure (sum of relative-weight gain, one tier up)",
        value_format=",.0f",
    )
    write_histogram(
        output_dir / "potential_weight_gain_histogram.svg",
        "Potential MS-DRG weight gain from one added MCC",
        f"Admissions in severity-split families by weight gain if one more MCC were coded ({fy_note})",
        [(label, severity.gain_mcc[label]) for label, _, _ in GAIN_BINS],
        x_label="Relative-weight gain from one added MCC",
        y_label="Admissions",
    )
    write_heatmap(
        output_dir / "tier_agreement_heatmap.svg",
        "Computed CC/MCC tier vs observed MS-DRG tier",
        f"Admissions with an observed MS-DRG in a severity-split family; shading = row share ({fy_note})",
        list(SEVERITY_LEVELS),
        list(OBSERVED_TIER_ORDER),
        severity.confusion,
        "Computed from secondary codes",
        "Observed MS-DRG tier (FY 2026 title)",
    )

    compared = sum(
        severity.agreement[key]
        for key in ("agree", "observed_drg_heavier_than_codes", "observed_drg_lighter_than_codes")
    )
    fragile = sum(count for (_, is_fragile), count in severity.level_fragile.items() if is_fragile)
    return {
        "admissions": severity.admissions,
        "computed_tier": {level: sum(severity.level_fragile[(level, flag)] for flag in (True, False))
                          for level in SEVERITY_LEVELS},
        "fragile_admissions": fragile,
        "fragile_share_of_cc_mcc_admissions": round(
            fragile / max(1, severity.admissions - severity.level_fragile[("none", False)]), 4
        ),
        "tier_agreement": dict(severity.agreement),
        "tier_agreement_rate": round(severity.agreement["agree"] / compared, 4) if compared else None,
        "cc_mcc_codes_seen_as_secondary": len(code_rows),
        "families_with_exposure": len(family_rows),
        "total_exposure_weight": round(sum(float(row["exposure_weight"]) for row in family_rows), 2),
    }


COHORT_LABEL = "notebook cohort"
COHORT_DESCRIPTION = (
    "admissions with in_cohort == True in the notebook's admissions.csv: all-ICD-10 coding, adult, "
    "discharge note, principal diagnosis and exactly one observed MS-DRG"
)


def display_path(path: Path, base: Path | None) -> str:
    """Path relative to ``base`` (with forward slashes) so metadata carries no home directories."""
    if base is None:
        return path.name
    try:
        return os.path.relpath(path.resolve(), base.resolve()).replace(os.sep, "/")
    except ValueError:  # different drive on Windows
        return path.name


def _format_float(value: float | None, digits: int = 4) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def analyze(
    cohort_dir: Path,
    dictionary_path: Path,
    ms_drg_path: Path,
    output_dir: Path,
    mcc_list_path: Path | None = None,
    cc_list_path: Path | None = None,
    lexical_cluster_threshold: float = 0.55,
    candidate_lexical_threshold: float = 0.50,
    minimum_principal_count: int = 10,
    candidate_limit: int = 500,
    rank_by: str = "weight-delta",
    pair_scope: str = "family",
    cross_minimum_principal_count: int = 25,
    cross_minimum_secondary_count: int = 100,
    cross_minimum_pair_count: int = 10,
    component_minimum_count: int = 25,
    component_minimum_lift: float = 20.0,
    component_minimum_confidence: float = 0.10,
    path_base: Path | None = None,
) -> dict[str, object]:
    admissions_path = cohort_dir / "admissions.csv"
    diagnoses_path = cohort_dir / "diagnoses.csv"
    cohort = load_cohort(admissions_path)
    if not cohort:
        raise EmptyCohortError(f"no admissions with in_cohort == True in {admissions_path}")
    descriptions = load_descriptions(dictionary_path)
    ms_drgs, ms_drg_info = load_ms_drg_table(ms_drg_path)
    drg_join = summarize_drg_join(cohort, ms_drgs, load_drg_descriptions(admissions_path, cohort))
    if mcc_list_path is not None and cc_list_path is not None:
        cc_mcc, cc_mcc_info = load_cc_mcc(mcc_list_path, cc_list_path)
    else:
        cc_mcc, cc_mcc_info = {}, {"cc_exclusions_applied": False, "loaded": False}
    list_years = {
        info.get("fiscal_year")
        for key, info in cc_mcc_info.items()
        if key in ("mcc_list", "cc_list") and isinstance(info, Mapping)
    }
    cc_mcc_info["matches_ms_drg_fiscal_year"] = bool(cc_mcc) and list_years == {ms_drg_info["fiscal_year"]}
    stats, counters = aggregate_diagnoses(
        iter_cohort_diagnoses(diagnoses_path, cohort), descriptions, cohort
    )
    if not stats:
        raise EmptyCohortError(f"no ICD-10-CM codes for the cohort in {diagnoses_path}")
    output_dir.mkdir(parents=True, exist_ok=True)
    assignments = build_similarity_clusters(stats, lexical_cluster_threshold)
    candidate_diagnostics: dict[str, int] = {}
    candidates = rank_candidate_pairs(
        stats,
        minimum_principal_count=minimum_principal_count,
        lexical_threshold=candidate_lexical_threshold,
        limit=candidate_limit,
        ms_drgs=ms_drgs,
        rank_by=rank_by,
        pair_scope=pair_scope,
        diagnostics=candidate_diagnostics,
    )
    cross_associations, cross_category_rows, cross_diagnostics = compute_cross_category_associations(
        iter_icd10_admissions(iter_cohort_diagnoses(diagnoses_path, cohort)),
        stats,
        minimum_principal_count=cross_minimum_principal_count,
        minimum_secondary_count=cross_minimum_secondary_count,
        minimum_pair_count=cross_minimum_pair_count,
    )
    cross_components = build_cross_category_components(
        cross_associations,
        minimum_count=component_minimum_count,
        minimum_lift=component_minimum_lift,
        minimum_confidence=component_minimum_confidence,
    )
    scanned_admissions = int(cross_diagnostics["admissions_scanned"])

    cluster_sizes = Counter(assignments.values())
    code_rows = []
    for code, item in sorted(stats.items(), key=lambda pair: (-pair[1].occurrence_count, pair[0])):
        tokens = tokenize_description(item.description)
        modal_drg = modal_value(item.hcfa_drgs)
        modal_info = ms_drgs.get(modal_drg)
        code_rows.append(
            {
                "code": code,
                "display_code": display_code(code),
                "category": code[:3],
                "description": item.description,
                "occurrence_count": item.occurrence_count,
                "principal_count": item.principal_count,
                "secondary_count": item.secondary_count,
                "similarity_cluster": assignments[code],
                "cluster_size": cluster_sizes[assignments[code]],
                "clinical_modifiers": ";".join(sorted(tokens & CLINICAL_MODIFIERS)),
                "modal_hcfa_drg": modal_drg,
                "distinct_hcfa_drgs": len(item.hcfa_drgs),
                "hcfa_drg_entropy": f"{entropy(item.hcfa_drgs):.4f}",
                "modal_drg_weight": _format_float(modal_info.weight if modal_info else None),
                "mean_drg_weight": _format_float(mean_drg_weight(item.hcfa_drgs, ms_drgs)),
                "modal_drg_mdc": modal_info.mdc if modal_info else "",
                "modal_drg_type": modal_info.drg_type if modal_info else "",
                "modal_drg_severity_tier": modal_info.severity_tier if modal_info else "",
                "cc_mcc_designation": cc_mcc.get(code, ""),
            }
        )
    write_csv(output_dir / "code_summary.csv", list(code_rows[0]), code_rows)

    category_rows = []
    by_category: dict[str, list[str]] = defaultdict(list)
    for code in stats:
        by_category[code[:3]].append(code)
    for category, codes in sorted(by_category.items()):
        category_rows.append(
            {
                "category": category,
                "category_description": descriptions.get(category, ""),
                "code_count": len(codes),
                "occurrence_count": sum(stats[code].occurrence_count for code in codes),
                "principal_count": sum(stats[code].principal_count for code in codes),
                "similarity_cluster_count": len({assignments[code] for code in codes}),
                "distinct_hcfa_drgs": len({drg for code in codes for drg in stats[code].hcfa_drgs}),
            }
        )
    category_rows.sort(key=lambda row: (-int(row["principal_count"]), str(row["category"])))
    write_csv(output_dir / "category_summary.csv", list(category_rows[0]), category_rows)

    candidate_rows = [
        {
            "rank": rank,
            "review_priority": f"{item.review_priority:.4f}",
            "category": item.category,
            "code_a": item.code_a,
            "description_a": item.description_a,
            "principal_count_a": item.principal_count_a,
            "modal_hcfa_drg_a": item.modal_drg_a,
            "drg_weight_a": _format_float(item.weight_a),
            "severity_tier_a": item.severity_tier_a,
            "code_b": item.code_b,
            "description_b": item.description_b,
            "principal_count_b": item.principal_count_b,
            "modal_hcfa_drg_b": item.modal_drg_b,
            "drg_weight_b": _format_float(item.weight_b),
            "severity_tier_b": item.severity_tier_b,
            "weight_delta": _format_float(item.weight_delta),
            "lexical_similarity": f"{item.lexical_similarity:.4f}",
            "code_similarity": f"{item.code_similarity:.4f}",
            "drg_jaccard": f"{item.drg_jaccard:.4f}",
            "modifiers_only_a": item.modifiers_only_a,
            "modifiers_only_b": item.modifiers_only_b,
        }
        for rank, item in enumerate(candidates, start=1)
    ]
    candidate_fields = [
        "rank", "review_priority", "category", "code_a", "description_a", "principal_count_a",
        "modal_hcfa_drg_a", "drg_weight_a", "severity_tier_a", "code_b", "description_b",
        "principal_count_b", "modal_hcfa_drg_b", "drg_weight_b", "severity_tier_b", "weight_delta",
        "lexical_similarity", "code_similarity", "drg_jaccard", "modifiers_only_a", "modifiers_only_b",
    ]
    write_csv(output_dir / "candidate_pairs.csv", candidate_fields, candidate_rows)

    cross_rows = []
    for item in cross_associations:
        principal_item = stats[item.principal_code]
        secondary_item = stats[item.secondary_code]
        component_id, component_size = cross_components.get(item.principal_code, ("", 0))
        if component_id and cross_components.get(item.secondary_code, ("", 0))[0] != component_id:
            component_id, component_size = "", 0
        cross_rows.append(
            {
                "association_score": f"{item.association_score:.6f}",
                "principal_code": item.principal_code,
                "principal_description": principal_item.description,
                "principal_category": item.principal_code[:3],
                "principal_count": item.principal_count,
                "secondary_code": item.secondary_code,
                "secondary_description": secondary_item.description,
                "secondary_category": item.secondary_code[:3],
                "secondary_admission_count": item.secondary_admission_count,
                "cooccurrence_count": item.cooccurrence_count,
                "support": f"{item.cooccurrence_count / scanned_admissions:.8f}",
                "confidence_principal_to_secondary": f"{item.confidence:.6f}",
                "confidence_secondary_to_principal": f"{item.reverse_confidence:.6f}",
                "lift": f"{item.lift:.6f}",
                "pointwise_mutual_information": f"{item.pointwise_mutual_information:.6f}",
                "secondary_clinical_modifiers": ";".join(
                    sorted(tokenize_description(secondary_item.description) & CLINICAL_MODIFIERS)
                ),
                "principal_modal_hcfa_drg": modal_value(principal_item.hcfa_drgs),
                "strong_component": component_id,
                "strong_component_size": component_size,
            }
        )
    cross_fields = list(cross_rows[0]) if cross_rows else [
        "association_score", "principal_code", "principal_description", "principal_category",
        "principal_count", "secondary_code", "secondary_description", "secondary_category",
        "secondary_admission_count", "cooccurrence_count", "support",
        "confidence_principal_to_secondary", "confidence_secondary_to_principal", "lift",
        "pointwise_mutual_information", "secondary_clinical_modifiers",
        "principal_modal_hcfa_drg", "strong_component", "strong_component_size",
    ]
    write_csv(output_dir / "cross_category_cooccurrence.csv", cross_fields, cross_rows)

    category_cross_output = []
    for row in cross_category_rows:
        category_cross_output.append(
            {
                "principal_category": row["principal_category"],
                "principal_category_description": descriptions.get(str(row["principal_category"]), ""),
                "secondary_category": row["secondary_category"],
                "secondary_category_description": descriptions.get(str(row["secondary_category"]), ""),
                "cooccurrence_count": row["cooccurrence_count"],
                "principal_category_count": row["principal_category_count"],
                "secondary_category_admission_count": row["secondary_category_admission_count"],
                "confidence_principal_to_secondary": f"{float(row['confidence']):.6f}",
                "lift": f"{float(row['lift']):.6f}",
                "pointwise_mutual_information": f"{float(row['pointwise_mutual_information']):.6f}",
            }
        )
    category_cross_fields = list(category_cross_output[0]) if category_cross_output else [
        "principal_category", "principal_category_description", "secondary_category",
        "secondary_category_description", "cooccurrence_count", "principal_category_count",
        "secondary_category_admission_count", "confidence_principal_to_secondary", "lift",
        "pointwise_mutual_information",
    ]
    write_csv(
        output_dir / "cross_category_category_pairs.csv",
        category_cross_fields,
        category_cross_output,
    )

    component_rows = []
    for code, (component_id, component_size) in sorted(
        cross_components.items(), key=lambda item: (item[1][0], item[0])
    ):
        component_rows.append(
            {
                "component": component_id,
                "component_size": component_size,
                "code": code,
                "description": stats[code].description,
                "category": code[:3],
                "occurrence_count": stats[code].occurrence_count,
                "principal_count": stats[code].principal_count,
            }
        )
    component_fields = list(component_rows[0]) if component_rows else [
        "component", "component_size", "code", "description", "category",
        "occurrence_count", "principal_count",
    ]
    write_csv(output_dir / "cross_category_components.csv", component_fields, component_rows)

    top_principal = sorted(stats.items(), key=lambda pair: (-pair[1].principal_count, pair[0]))[:25]
    write_horizontal_bar_chart(
        output_dir / "top_principal_codes.svg",
        "Most frequent principal ICD-10-CM codes",
        f"{COHORT_LABEL.capitalize()} ({len(cohort):,} admissions); counts are admissions where the code is principal",
        [(f"{display_code(code)}  {item.description[:38]}", item.principal_count) for code, item in top_principal],
    )
    write_horizontal_bar_chart(
        output_dir / "top_categories.svg",
        "Most frequent principal ICD-10-CM categories",
        "Three-character categories aggregate closely related ICD-10-CM codes",
        [
            (f"{row['category']}  {str(row['category_description'])[:45]}", int(row["principal_count"]))
            for row in category_rows[:25]
        ],
    )
    write_histogram(
        output_dir / "principal_frequency_histogram.svg",
        "Principal-code frequency distribution",
        "Number of distinct ICD-10-CM codes in each admission-frequency bin",
        frequency_bins(item.principal_count for item in stats.values() if item.principal_count),
    )
    write_histogram(
        output_dir / "cluster_size_histogram.svg",
        "Similarity-cluster size distribution",
        "Clusters combine code hierarchy and diagnosis-description overlap",
        frequency_bins(cluster_sizes.values()),
    )
    write_horizontal_float_bar_chart(
        output_dir / "top_cross_category_associations.svg",
        "Top cross-category principal-to-secondary associations",
        "Association score combines pair support, lift, and directional confidence",
        [
            (
                f"{display_code(item.principal_code)} -> {display_code(item.secondary_code)}  "
                f"(n={item.cooccurrence_count:,}, lift={item.lift:.1f})",
                item.association_score,
            )
            for item in cross_associations[:25]
        ],
    )

    # CC/MCC severity, tier agreement and weight uplift.
    rare_codes = frozenset(code for code, item in stats.items() if item.occurrence_count < RARE_CODE_THRESHOLD)
    severity = summarize_severity(
        iter_icd10_admissions(iter_cohort_diagnoses(diagnoses_path, cohort)),
        cohort,
        ms_drgs,
        cc_mcc,
        rare_codes,
    )
    severity_metadata = write_severity_outputs(output_dir, severity, stats, ms_drgs, cc_mcc)
    total_rows = sum(item.occurrence_count for item in stats.values())
    principal_codes = [item for item in stats.values() if item.principal_count]
    rare_metadata = {
        "threshold": RARE_CODE_THRESHOLD,
        "distinct_codes": len(stats),
        "codes_below_threshold": len(rare_codes),
        "share_of_codes": round(len(rare_codes) / len(stats), 4),
        "share_of_diagnosis_rows": round(
            sum(stats[code].occurrence_count for code in rare_codes) / total_rows, 4
        ),
        "admissions_with_a_rare_code": severity.admissions_with_rare_code,
        "share_of_admissions_with_a_rare_code": round(
            severity.admissions_with_rare_code / severity.admissions, 4
        ) if severity.admissions else 0.0,
        "principal_codes": len(principal_codes),
        "principal_codes_below_threshold": sum(item.principal_count < RARE_CODE_THRESHOLD for item in principal_codes),
        "share_of_principal_admissions_with_rare_principal": round(
            sum(item.principal_count for item in principal_codes if item.principal_count < RARE_CODE_THRESHOLD)
            / max(1, sum(item.principal_count for item in principal_codes)),
            4,
        ),
        "rare_codes_that_are_mcc": sum(cc_mcc.get(code) == "MCC" for code in rare_codes),
        "rare_codes_that_are_cc": sum(cc_mcc.get(code) == "CC" for code in rare_codes),
    }

    metadata: dict[str, object] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort": COHORT_LABEL,
        "cohort_definition": COHORT_DESCRIPTION,
        "counts": {"cohort_admissions": len(cohort), **counters},
        "dictionary_icd10_codes": len(descriptions),
        "ms_drg_table": ms_drg_info,
        "drg_join": drg_join,
        "similarity_clusters": len(cluster_sizes),
        "non_singleton_clusters": sum(size > 1 for size in cluster_sizes.values()),
        "candidate_pairs_written": len(candidates),
        "candidate_pairs": candidate_diagnostics,
        "cross_category": cross_diagnostics,
        "strong_cross_category_components": len({value[0] for value in cross_components.values()}),
        "cc_mcc_lists": cc_mcc_info,
        "severity": severity_metadata,
        "rare_codes": rare_metadata,
        "parameters": {
            "lexical_cluster_threshold": lexical_cluster_threshold,
            "candidate_lexical_threshold": candidate_lexical_threshold,
            "minimum_principal_count": minimum_principal_count,
            "candidate_limit": candidate_limit,
            "rank_by": rank_by,
            "pair_scope": pair_scope,
            "cross_minimum_principal_count": cross_minimum_principal_count,
            "cross_minimum_secondary_count": cross_minimum_secondary_count,
            "cross_minimum_pair_count": cross_minimum_pair_count,
            "component_minimum_count": component_minimum_count,
            "component_minimum_lift": component_minimum_lift,
            "component_minimum_confidence": component_minimum_confidence,
        },
        "sources": {
            "cohort_admissions": display_path(admissions_path, path_base),
            "cohort_diagnoses": display_path(diagnoses_path, path_base),
            "dictionary": display_path(dictionary_path, path_base),
            "ms_drg_table": display_path(ms_drg_path, path_base),
            "mcc_list": display_path(mcc_list_path, path_base) if mcc_list_path else None,
            "cc_list": display_path(cc_list_path, path_base) if cc_list_path else None,
        },
        "privacy": "Aggregate code-level output only; no hadm_id, subject_id, or note text is written.",
    }
    (output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8", newline="\n")
    write_report(
        output_dir / "README.md",
        metadata,
        code_rows,
        category_rows,
        candidate_rows,
        cross_rows,
    )
    return metadata


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    return list(open_csv(path)) if path.exists() else []


def severity_report_lines(output_dir: Path, metadata: Mapping[str, object]) -> list[str]:
    severity = metadata.get("severity")
    rare = metadata.get("rare_codes")
    if not isinstance(severity, Mapping) or not isinstance(rare, Mapping):
        return []
    tiers = severity["computed_tier"]
    agreement = severity["tier_agreement"]
    assert isinstance(tiers, Mapping) and isinstance(agreement, Mapping)
    admissions = int(severity["admissions"]) or 1
    rate = severity.get("tier_agreement_rate")
    lines = [
        "",
        "## CC/MCC severity and upcoding exposure",
        "",
        "Each admission's secondary codes are checked against the FY 2026 MCC and CC lists (CC exclusions",
        "not applied). An admission's computed tier is MCC if any secondary code is an MCC, else CC if any",
        "is a CC. It is fragile when that tier rests on a single code, so one added (or dropped) code would",
        "change the DRG within a severity-split family. These are the admissions where upcoding pays.",
        "",
        f"- Computed tier: MCC {int(tiers['MCC']):,} ({int(tiers['MCC']) / admissions:.1%}), "
        f"CC {int(tiers['CC']):,} ({int(tiers['CC']) / admissions:.1%}), "
        f"none {int(tiers['none']):,} ({int(tiers['none']) / admissions:.1%})",
        f"- Fragile admissions: {int(severity['fragile_admissions']):,} "
        f"({float(severity['fragile_share_of_cc_mcc_admissions']):.1%} of admissions with a CC or MCC)",
        f"- Computed tier matches the observed MS-DRG in "
        f"{f'{float(rate):.1%}' if rate is not None else 'n/a'} of comparable admissions "
        f"({int(agreement.get('agree', 0)):,} agree, "
        f"{int(agreement.get('observed_drg_heavier_than_codes', 0)):,} observed heavier, "
        f"{int(agreement.get('observed_drg_lighter_than_codes', 0)):,} observed lighter; "
        f"{int(agreement.get('unsplit_family', 0)):,} in unsplit families and "
        f"{int(agreement.get('drg_without_fy_weight', 0)):,} without a FY 2026 weight not compared)",
        f"- Total one-tier-up exposure: {float(severity['total_exposure_weight']):,.1f} relative-weight units "
        f"across {int(severity['families_with_exposure']):,} DRG families",
        "",
        "### Secondary codes most often the sole tier-lifting CC/MCC",
        "",
        "| Code | Description | Designation | Secondary admissions | Sole lifting | Mean weight uplift |",
        "|---|---|---|---:|---:|---:|",
    ]
    for row in _read_csv_rows(output_dir / "cc_mcc_code_summary.csv")[:15]:
        lines.append(
            f"| {row['display_code']} | {row['description']} | {row['designation']} | "
            f"{int(row['secondary_count']):,} | {int(row['sole_lift_count']):,} | {row['mean_weight_uplift']} |"
        )
    lines += [
        "",
        "### DRG families with the most one-tier-up exposure",
        "",
        "| MDC | Family | DRGs (tiers) | Admissions | Exposure |",
        "|---|---|---|---:|---:|",
    ]
    for row in _read_csv_rows(output_dir / "tier_uplift_by_family.csv")[:10]:
        drgs = ", ".join(
            f"{drg} ({tier})" for drg, tier in zip(row["drgs"].split(";"), row["tiers"].split(";"))
        )
        lines.append(
            f"| {row['mdc']} | {row['family'].title()} | {drgs} | {int(row['admissions']):,} | "
            f"{float(row['exposure_weight']):,.1f} |"
        )
    lines += [
        "",
        "### Rare codes",
        "",
        f"{int(rare['codes_below_threshold']):,} of {int(rare['distinct_codes']):,} distinct codes "
        f"({float(rare['share_of_codes']):.1%}) occur fewer than {rare['threshold']} times. They account for "
        f"{float(rare['share_of_diagnosis_rows']):.2%} of diagnosis rows but appear in "
        f"{float(rare['share_of_admissions_with_a_rare_code']):.1%} of admissions; "
        f"{int(rare['rare_codes_that_are_mcc']):,} are MCCs and {int(rare['rare_codes_that_are_cc']):,} are CCs.",
        "",
        "Figures: `severity_tiers.svg`, `top_sole_lift_codes.svg`, `top_family_exposure.svg`,",
        "`potential_weight_gain_histogram.svg`, `tier_agreement_heatmap.svg`.",
    ]
    return lines


def write_report(
    path: Path,
    metadata: Mapping[str, object],
    code_rows: Sequence[Mapping[str, object]],
    category_rows: Sequence[Mapping[str, object]],
    candidate_rows: Sequence[Mapping[str, object]],
    cross_rows: Sequence[Mapping[str, object]],
) -> None:
    counts = metadata["counts"]
    table = metadata["ms_drg_table"]
    drg_join = metadata["drg_join"]
    parameters = metadata["parameters"]
    assert isinstance(counts, Mapping) and isinstance(table, Mapping)
    assert isinstance(drg_join, Mapping) and isinstance(parameters, Mapping)
    fiscal_year = table.get("fiscal_year") or "unknown"
    rank_note = (
        "Pairs are ranked by the absolute difference of their modal MS-DRG weights (non-zero deltas "
        "first, then zero deltas, then pairs missing a weight), with ties broken by the similarity "
        "priority score."
        if parameters.get("rank_by") == "weight-delta"
        else "Pairs are ranked by the similarity priority score."
    )
    candidate_counts = metadata.get("candidate_pairs") or {}
    assert isinstance(candidate_counts, Mapping)
    scope = parameters.get("pair_scope")
    scope_note = {
        "family": "Pair scope `family`: both modal MS-DRGs must have a weight and share MDC, TYPE and "
        "title stem, so they differ only in their CC/MCC split (identical DRGs qualify with delta 0).",
        "mdc": "Pair scope `mdc`: both modal MS-DRGs must have a weight and share an MDC.",
        "all": "Pair scope `all`: any modal MS-DRG combination qualifies.",
    }.get(str(scope), "")
    scope_counts = (
        f"{int(candidate_counts.get('qualifying_pairs', 0)):,} of "
        f"{int(candidate_counts.get('similar_pairs', 0)):,} similar pairs qualify "
        f"({int(candidate_counts.get('qualifying_pairs_nonzero_delta', 0)):,} with a non-zero weight delta); "
        f"{int(candidate_counts.get('excluded_out_of_scope', 0)):,} were outside the scope and "
        f"{int(candidate_counts.get('excluded_missing_weight', 0)):,} lacked a FY {fiscal_year} weight."
    )
    lines = [
        "# Preliminary ICD-10-CM analysis",
        "",
        f"This directory contains aggregate results for the {metadata['cohort']}: {metadata['cohort_definition']}.",
        "The clusters are screening neighborhoods for human review, not evidence of upcoding.",
        "",
        "## Cohort summary",
        "",
        f"- Cohort admissions: {int(counts['cohort_admissions']):,}",
        f"- ICD-10-CM diagnosis rows: {int(counts['icd10_rows']):,}",
        f"- Admissions represented: {int(counts['admissions']):,}",
        f"- Distinct codes: {int(counts['unique_codes']):,}",
        f"- Distinct principal codes: {int(counts['principal_codes']):,}",
        f"- Similarity clusters: {int(metadata['similarity_clusters']):,}",
        f"- Non-singleton clusters: {int(metadata['non_singleton_clusters']):,}",
        f"- Reported cross-category associations: {len(cross_rows):,}",
        f"- MS-DRG weights: FY {fiscal_year} CMS Table 5 (`{table.get('file')}`, column "
        f"\"{table.get('weight_column')}\")",
        f"- Cohort admissions whose MS-DRG has a FY {fiscal_year} weight: "
        f"{int(drg_join['admissions_matched_with_weight']):,}; not in the table: "
        f"{int(drg_join['admissions_unmatched']):,} ({int(drg_join['distinct_unmatched_drgs']):,} DRGs)",
        "",
        "## Highest-frequency principal codes",
        "",
        "| Code | Description | Principal admissions |",
        "|---|---|---:|",
    ]
    for row in sorted(code_rows, key=lambda item: (-int(item["principal_count"]), str(item["code"])))[:15]:
        lines.append(f"| {row['display_code']} | {row['description']} | {int(row['principal_count']):,} |")
    lines += [
        "",
        "## Highest-frequency categories",
        "",
        "| Category | Description | Principal admissions | Used codes |",
        "|---|---|---:|---:|",
    ]
    for row in category_rows[:15]:
        lines.append(
            f"| {row['category']} | {row['category_description']} | "
            f"{int(row['principal_count']):,} | {int(row['code_count']):,} |"
        )
    lines += [
        "",
        "## Candidate neighboring diagnoses",
        "",
        "These pairs share a three-character category and similar description language, while also",
        "showing a clinical-modifier contrast or different modal observed HCFA DRGs. Codes with fewer",
        f"than {parameters.get('minimum_principal_count')} principal admissions are excluded. {rank_note}",
        f"Weights are FY {fiscal_year} relative weights of each code's modal MS-DRG; weight delta is b minus a.",
        "",
        f"{scope_note} {scope_counts}",
        "",
        "| Pair | Descriptions | Principal counts | Modal MS-DRGs | Severity tiers | Weights | Weight delta | Priority |",
        "|---|---|---:|---|---|---|---:|---:|",
    ]
    for row in candidate_rows[:20]:
        lines.append(
            f"| {display_code(str(row['code_a']))} / {display_code(str(row['code_b']))} | "
            f"{row['description_a']} / {row['description_b']} | "
            f"{int(row['principal_count_a']):,} / {int(row['principal_count_b']):,} | "
            f"{row['modal_hcfa_drg_a']} / {row['modal_hcfa_drg_b']} | "
            f"{row['severity_tier_a']} / {row['severity_tier_b']} | "
            f"{row['drg_weight_a']} / {row['drg_weight_b']} | {row['weight_delta']} | {row['review_priority']} |"
        )
    lines += [
        "",
        "## Cross-category principal-to-secondary associations",
        "",
        "These relationships measure how often a secondary (non-principal) code accompanies a principal",
        "diagnosis. Lift compares the observed pair frequency with the frequency expected if the two codes",
        "were independent; support and lift share one denominator, the admissions with a principal code.",
        "Association score combines support, lift, and directional confidence.",
        "",
        "| Principal | Secondary | Pair count | Confidence | Lift | Score |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in cross_rows[:25]:
        lines.append(
            f"| {display_code(str(row['principal_code']))} {row['principal_description']} | "
            f"{display_code(str(row['secondary_code']))} {row['secondary_description']} | "
            f"{int(row['cooccurrence_count']):,} | "
            f"{float(row['confidence_principal_to_secondary']):.1%} | "
            f"{float(row['lift']):.2f} | {float(row['association_score']):.3f} |"
        )
    lines += severity_report_lines(path.parent, metadata)
    lines += [
        "",
        "## Interpretation limits",
        "",
        "- Description and code similarity identify plausible substitution neighborhoods, not fraud.",
        "- An HCFA DRG association is observational and confounded by all other codes in the admission.",
        "- DRG code numbers have no ordinal reimbursement meaning; use the joined relative weights instead.",
        "- MIMIC-IV DRGs were assigned by several grouper versions over its collection years, but the",
        f"  weights come from a single release (FY {fiscal_year}). DRGs renumbered or retired since then do",
        "  not match, and matched numbers may have been regrouped. "
        f"{int(drg_join.get('admissions_title_drift', 0)):,} cohort admissions have a MIMIC DRG title that",
        f"  differs from the FY {fiscal_year} title (description-word Jaccard < "
        f"{drg_join.get('title_drift_jaccard_threshold', 0.5)}). Weight deltas are a proxy for the payment",
        "  incentive, not a re-grouping of each admission.",
        "- Observed severity tiers are parsed from MS-DRG titles. Computed tiers apply the complete",
        "  FY 2026 MCC (6I) and CC (6J) lists to each admission's secondary codes. CC exclusions (Table 6K:",
        "  a CC/MCC that does not count with certain principal diagnoses) are not applied, so computed tiers",
        "  are an upper bound and fragile/sole-lift counts are approximate.",
        "- Weight uplift and exposure are relative-weight differences within one DRG family, a proxy for",
        "  the payment at stake; they ignore other grouping logic and are not claims of improper coding.",
        "- Rare diagnoses and codes without principal-diagnosis observations are retained in the code",
        "  table but are excluded from the candidate-pair table.",
        "",
        "## Files",
        "",
        "- `code_summary.csv`: one row per observed ICD-10-CM diagnosis code (with CC/MCC designation).",
        "- `cc_mcc_code_summary.csv`: secondary CC/MCC codes, how often each is the sole tier-lifting code,",
        "  and the weight uplift it accounts for.",
        "- `tier_uplift_by_family.csv`: severity-split DRG families with admissions and weight by tier and",
        "  one-tier-up exposure.",
        "- `admission_tier_summary.csv`: computed tier x fragile counts, potential-gain distributions,",
        "  CC/MCC codes per admission, and tier agreement.",
        "- `tier_agreement.csv`: computed tier vs observed MS-DRG tier counts.",
        "- `category_summary.csv`: aggregate three-character ICD categories.",
        "- `candidate_pairs.csv`: prioritized similar-code pairs for manual review.",
        "- `cross_category_cooccurrence.csv`: principal-to-secondary code association edges.",
        "- `cross_category_category_pairs.csv`: category-level cross-category associations.",
        "- `cross_category_components.csv`: strong-association screening components.",
        "- `*.svg`: portable aggregate figures.",
        "- `metadata.json`: inputs, parameters, counts, and provenance.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
