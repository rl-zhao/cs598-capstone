"""Aggregate ICD-10-CM similarity analysis for MIMIC-IV.

The module intentionally uses only the Python standard library.  It produces
code-level aggregates and never writes admission identifiers or note text.
"""

from __future__ import annotations

import csv
import gzip
import html
import json
import math
import re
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


@dataclass
class CodeStats:
    description: str
    occurrence_count: int = 0
    principal_count: int = 0
    hcfa_drgs: Counter[str] = field(default_factory=Counter)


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


@dataclass(frozen=True)
class CrossCategoryAssociation:
    principal_code: str
    secondary_code: str
    cooccurrence_count: int
    principal_count: int
    secondary_admission_count: int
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


def load_discharge_hadm_ids(path: Path) -> set[str]:
    return {row["hadm_id"] for row in open_csv(path) if row.get("hadm_id")}


def load_hcfa_drgs(path: Path, eligible_hadm_ids: set[str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in open_csv(path):
        hadm_id = row["hadm_id"]
        if row["drg_type"] != "HCFA":
            continue
        if eligible_hadm_ids is not None and hadm_id not in eligible_hadm_ids:
            continue
        # MIMIC ordinarily has one HCFA DRG per admission. Keep the first if not.
        result.setdefault(hadm_id, row["drg_code"].strip())
    return result


def aggregate_diagnoses(
    diagnoses_path: Path,
    descriptions: Mapping[str, str],
    hcfa_by_hadm: Mapping[str, str],
    eligible_hadm_ids: set[str] | None,
) -> tuple[dict[str, CodeStats], dict[str, int]]:
    stats: dict[str, CodeStats] = {}
    counters = Counter()
    seen_hadm: set[str] = set()

    for row in open_csv(diagnoses_path):
        if row["icd_version"] != "10":
            continue
        counters["icd10_rows_before_cohort_filter"] += 1
        hadm_id = row["hadm_id"]
        if eligible_hadm_ids is not None and hadm_id not in eligible_hadm_ids:
            continue
        code = normalize_code(row["icd_code"])
        if not code:
            continue
        seen_hadm.add(hadm_id)
        counters["icd10_rows"] += 1
        code_stats = stats.setdefault(code, CodeStats(descriptions.get(code, "")))
        code_stats.occurrence_count += 1
        if row["seq_num"] == "1":
            counters["principal_rows"] += 1
            code_stats.principal_count += 1
            drg = hcfa_by_hadm.get(hadm_id)
            if drg:
                code_stats.hcfa_drgs[drg] += 1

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


def rank_candidate_pairs(
    stats: Mapping[str, CodeStats],
    minimum_principal_count: int,
    lexical_threshold: float,
    limit: int,
) -> list[PairCandidate]:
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
                    )
                )
    return sorted(
        candidates,
        key=lambda item: (-item.review_priority, item.category, item.code_a, item.code_b),
    )[:limit]


def iter_icd10_admissions(
    diagnoses_path: Path,
    eligible_hadm_ids: set[str] | None,
) -> Iterator[tuple[str, str, frozenset[str]]]:
    """Yield ``(hadm_id, principal_code, all_codes)`` from a hadm-sorted file.

    MIMIC-IV diagnosis rows are grouped by admission.  The function checks for
    non-contiguous reappearance of an admission so a differently sorted input
    cannot silently produce incorrect co-occurrence counts.
    """
    current_hadm = ""
    principal = ""
    codes: set[str] = set()
    completed: set[str] = set()

    def emit() -> tuple[str, str, frozenset[str]] | None:
        if current_hadm and principal and codes:
            return current_hadm, principal, frozenset(codes)
        return None

    for row in open_csv(diagnoses_path):
        hadm_id = row["hadm_id"]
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

        if eligible_hadm_ids is not None and hadm_id not in eligible_hadm_ids:
            continue
        if row["icd_version"] != "10":
            continue
        code = normalize_code(row["icd_code"])
        if not code:
            continue
        codes.add(code)
        if row["seq_num"] == "1":
            principal = code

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
    """Calculate principal-to-secondary, cross-category association metrics."""
    qualifying_principals = {
        code for code, item in stats.items() if item.principal_count >= minimum_principal_count
    }
    qualifying_secondaries = {
        code for code, item in stats.items() if item.occurrence_count >= minimum_secondary_count
    }
    pair_counts: Counter[tuple[str, str]] = Counter()
    secondary_presence: Counter[str] = Counter()
    principal_category_counts: Counter[str] = Counter()
    secondary_category_presence: Counter[str] = Counter()
    category_pair_counts: Counter[tuple[str, str]] = Counter()
    admission_count = 0

    for _, principal, all_codes in admissions:
        admission_count += 1
        principal_category = principal[:3]
        principal_category_counts[principal_category] += 1
        present_categories = {code[:3] for code in all_codes}
        for category in present_categories:
            secondary_category_presence[category] += 1
            if category != principal_category:
                category_pair_counts[(principal_category, category)] += 1

        present_eligible_secondaries = all_codes & qualifying_secondaries
        for secondary in present_eligible_secondaries:
            secondary_presence[secondary] += 1
        if principal not in qualifying_principals:
            continue
        for secondary in present_eligible_secondaries:
            if secondary != principal and secondary[:3] != principal_category:
                pair_counts[(principal, secondary)] += 1

    associations: list[CrossCategoryAssociation] = []
    for (principal, secondary), count in pair_counts.items():
        if count < minimum_pair_count:
            continue
        principal_count = stats[principal].principal_count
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


def write_csv(path: Path, fieldnames: Sequence[str], rows: Iterable[Mapping[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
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


def write_horizontal_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    labels_and_values: Sequence[tuple[str, int]],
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
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8")


def write_horizontal_float_bar_chart(
    path: Path,
    title: str,
    subtitle: str,
    labels_and_values: Sequence[tuple[str, float]],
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
        parts.append(f'<text x="{left + bar_width + 7:.1f}" y="{y + 14}" class="value">{value:.3f}</text>')
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8")


def write_histogram(
    path: Path,
    title: str,
    subtitle: str,
    labels_and_values: Sequence[tuple[str, int]],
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
    path.write_text(_svg_document(title, subtitle, "\n".join(parts), width, height), encoding="utf-8")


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


def analyze(
    diagnoses_path: Path,
    dictionary_path: Path,
    drgcodes_path: Path,
    discharge_notes_path: Path | None,
    output_dir: Path,
    lexical_cluster_threshold: float = 0.55,
    candidate_lexical_threshold: float = 0.50,
    minimum_principal_count: int = 10,
    candidate_limit: int = 500,
    cross_minimum_principal_count: int = 25,
    cross_minimum_secondary_count: int = 100,
    cross_minimum_pair_count: int = 10,
) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    descriptions = load_descriptions(dictionary_path)
    eligible_hadm_ids = load_discharge_hadm_ids(discharge_notes_path) if discharge_notes_path else None
    hcfa_by_hadm = load_hcfa_drgs(drgcodes_path, eligible_hadm_ids)
    stats, counters = aggregate_diagnoses(
        diagnoses_path, descriptions, hcfa_by_hadm, eligible_hadm_ids
    )
    assignments = build_similarity_clusters(stats, lexical_cluster_threshold)
    candidates = rank_candidate_pairs(
        stats,
        minimum_principal_count=minimum_principal_count,
        lexical_threshold=candidate_lexical_threshold,
        limit=candidate_limit,
    )
    cross_associations, cross_category_rows, cross_diagnostics = compute_cross_category_associations(
        iter_icd10_admissions(diagnoses_path, eligible_hadm_ids),
        stats,
        minimum_principal_count=cross_minimum_principal_count,
        minimum_secondary_count=cross_minimum_secondary_count,
        minimum_pair_count=cross_minimum_pair_count,
    )
    cross_components = build_cross_category_components(cross_associations)

    cluster_sizes = Counter(assignments.values())
    code_rows = []
    for code, item in sorted(stats.items(), key=lambda pair: (-pair[1].occurrence_count, pair[0])):
        tokens = tokenize_description(item.description)
        code_rows.append(
            {
                "code": code,
                "display_code": display_code(code),
                "category": code[:3],
                "description": item.description,
                "occurrence_count": item.occurrence_count,
                "principal_count": item.principal_count,
                "similarity_cluster": assignments[code],
                "cluster_size": cluster_sizes[assignments[code]],
                "clinical_modifiers": ";".join(sorted(tokens & CLINICAL_MODIFIERS)),
                "modal_hcfa_drg": modal_value(item.hcfa_drgs),
                "distinct_hcfa_drgs": len(item.hcfa_drgs),
                "hcfa_drg_entropy": f"{entropy(item.hcfa_drgs):.4f}",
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
            "review_priority": f"{item.review_priority:.4f}",
            "category": item.category,
            "code_a": item.code_a,
            "description_a": item.description_a,
            "principal_count_a": item.principal_count_a,
            "modal_hcfa_drg_a": item.modal_drg_a,
            "code_b": item.code_b,
            "description_b": item.description_b,
            "principal_count_b": item.principal_count_b,
            "modal_hcfa_drg_b": item.modal_drg_b,
            "lexical_similarity": f"{item.lexical_similarity:.4f}",
            "code_similarity": f"{item.code_similarity:.4f}",
            "drg_jaccard": f"{item.drg_jaccard:.4f}",
            "modifiers_only_a": item.modifiers_only_a,
            "modifiers_only_b": item.modifiers_only_b,
        }
        for item in candidates
    ]
    candidate_fields = [
        "review_priority", "category", "code_a", "description_a", "principal_count_a",
        "modal_hcfa_drg_a", "code_b", "description_b", "principal_count_b",
        "modal_hcfa_drg_b", "lexical_similarity", "code_similarity", "drg_jaccard",
        "modifiers_only_a", "modifiers_only_b",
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
                "support": f"{item.cooccurrence_count / counters['admissions']:.8f}",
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
        "Discharge-summary cohort; counts are admissions where the code is principal",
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

    metadata: dict[str, object] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort": "admissions_with_discharge_summary" if discharge_notes_path else "all_admissions",
        "counts": counters,
        "dictionary_icd10_codes": len(descriptions),
        "similarity_clusters": len(cluster_sizes),
        "non_singleton_clusters": sum(size > 1 for size in cluster_sizes.values()),
        "candidate_pairs_written": len(candidates),
        "cross_category": cross_diagnostics,
        "strong_cross_category_components": len({value[0] for value in cross_components.values()}),
        "parameters": {
            "lexical_cluster_threshold": lexical_cluster_threshold,
            "candidate_lexical_threshold": candidate_lexical_threshold,
            "minimum_principal_count": minimum_principal_count,
            "candidate_limit": candidate_limit,
            "cross_minimum_principal_count": cross_minimum_principal_count,
            "cross_minimum_secondary_count": cross_minimum_secondary_count,
            "cross_minimum_pair_count": cross_minimum_pair_count,
            "component_minimum_count": 25,
            "component_minimum_lift": 20.0,
            "component_minimum_confidence": 0.10,
        },
        "sources": {
            "diagnoses": str(diagnoses_path),
            "dictionary": str(dictionary_path),
            "drgcodes": str(drgcodes_path),
            "discharge_notes": str(discharge_notes_path) if discharge_notes_path else None,
        },
        "privacy": "Aggregate code-level output only; no hadm_id, subject_id, or note text is written.",
    }
    (output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    write_report(
        output_dir / "README.md",
        metadata,
        code_rows,
        category_rows,
        candidate_rows,
        cross_rows,
    )
    return metadata


def write_report(
    path: Path,
    metadata: Mapping[str, object],
    code_rows: Sequence[Mapping[str, object]],
    category_rows: Sequence[Mapping[str, object]],
    candidate_rows: Sequence[Mapping[str, object]],
    cross_rows: Sequence[Mapping[str, object]],
) -> None:
    counts = metadata["counts"]
    assert isinstance(counts, Mapping)
    lines = [
        "# Preliminary ICD-10-CM analysis",
        "",
        "This directory contains aggregate results for MIMIC-IV admissions with a discharge summary.",
        "The clusters are screening neighborhoods for human review, not evidence of upcoding.",
        "",
        "## Cohort summary",
        "",
        f"- ICD-10-CM diagnosis rows: {int(counts['icd10_rows']):,}",
        f"- Admissions represented: {int(counts['admissions']):,}",
        f"- Distinct codes: {int(counts['unique_codes']):,}",
        f"- Distinct principal codes: {int(counts['principal_codes']):,}",
        f"- Similarity clusters: {int(metadata['similarity_clusters']):,}",
        f"- Non-singleton clusters: {int(metadata['non_singleton_clusters']):,}",
        f"- Reported cross-category associations: {len(cross_rows):,}",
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
        "showing a clinical-modifier contrast or different modal observed HCFA DRGs. Priority is a",
        "triage score only; DRG numbers are not reimbursement weights.",
        "",
        "| Pair | Descriptions | Principal counts | Modal HCFA DRGs | Priority |",
        "|---|---|---:|---|---:|",
    ]
    for row in candidate_rows[:20]:
        lines.append(
            f"| {display_code(str(row['code_a']))} / {display_code(str(row['code_b']))} | "
            f"{row['description_a']} / {row['description_b']} | "
            f"{int(row['principal_count_a']):,} / {int(row['principal_count_b']):,} | "
            f"{row['modal_hcfa_drg_a']} / {row['modal_hcfa_drg_b']} | {row['review_priority']} |"
        )
    lines += [
        "",
        "## Cross-category principal-to-secondary associations",
        "",
        "These relationships measure how often a secondary code accompanies a principal diagnosis.",
        "Lift compares the observed pair frequency with the frequency expected if the two codes were",
        "independent. Association score combines support, lift, and directional confidence.",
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
    lines += [
        "",
        "## Interpretation limits",
        "",
        "- Description and code similarity identify plausible substitution neighborhoods, not fraud.",
        "- An HCFA DRG association is observational and confounded by all other codes in the admission.",
        "- DRG code numbers have no ordinal reimbursement meaning. Relative weights must be joined from",
        "  the same pinned CMS grouper release before estimating financial incentives.",
        "- Rare diagnoses and codes without principal-diagnosis observations are retained in the code",
        "  table but are intentionally down-ranked in the candidate-pair table.",
        "",
        "## Files",
        "",
        "- `code_summary.csv`: one row per observed ICD-10-CM diagnosis code.",
        "- `category_summary.csv`: aggregate three-character ICD categories.",
        "- `candidate_pairs.csv`: prioritized similar-code pairs for manual review.",
        "- `cross_category_cooccurrence.csv`: principal-to-secondary code association edges.",
        "- `cross_category_category_pairs.csv`: category-level cross-category associations.",
        "- `cross_category_components.csv`: strong-association screening components.",
        "- `*.svg`: portable aggregate figures.",
        "- `metadata.json`: inputs, parameters, counts, and provenance.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
