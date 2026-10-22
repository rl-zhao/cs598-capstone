"""Run CMS MS-DRG V43 on the processed MIMIC-IV cohort and summarize results.

Row-level files are written only to the protected derived-data directory.
Repository outputs contain aggregate counts, statistics, and SVG figures.
"""

from __future__ import annotations

import csv
import html
import json
import math
import os
import statistics
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from data.icd10_analysis import MsDrg, load_ms_drg_table, normalize_code, normalize_drg, open_csv


INPUT_HEADER = (
    "hadm_id",
    "age",
    "sex",
    "discharge_status",
    "principal_dx",
    "secondary_dxes",
    "procedures",
)

WEIGHT_BIN_EDGES = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0, 15.0, 20.0, math.inf)


@dataclass(frozen=True)
class CohortAdmission:
    age: int
    sex: str
    discharge_status: str
    principal_dx: str
    observed_drg: str


def _truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes"}


def load_cohort_admissions(path: Path, limit: int | None = None) -> dict[str, CohortAdmission]:
    """Load only the grouper fields for admissions marked ``in_cohort``."""
    cohort: dict[str, CohortAdmission] = {}
    for row in open_csv(path):
        if not _truthy(row["in_cohort"]):
            continue
        hadm_id = row["hadm_id"].strip()
        cohort[hadm_id] = CohortAdmission(
            age=int(float(row["age"])),
            sex=row["gender"].strip().upper(),
            discharge_status=row["discharge_status"].strip(),
            principal_dx=normalize_code(row["principal_dx"]),
            observed_drg=normalize_drg(row["ms_drg"]),
        )
        if limit is not None and len(cohort) >= limit:
            break
    if not cohort:
        raise ValueError(f"No cohort admissions found in {path}")
    return cohort


def _load_code_lists(
    path: Path,
    cohort: Mapping[str, CohortAdmission],
    code_column: str,
    exclude_principal: bool = False,
) -> dict[str, list[str]]:
    values: dict[str, list[str]] = defaultdict(list)
    for row in open_csv(path):
        hadm_id = row["hadm_id"].strip()
        if hadm_id not in cohort:
            continue
        if exclude_principal and _truthy(row.get("is_principal", "")):
            continue
        code = normalize_code(row[code_column])
        if code:
            values[hadm_id].append(code)
    return values


def prepare_claims(
    admissions_path: Path,
    diagnoses_path: Path,
    procedures_path: Path,
    output_path: Path,
    limit: int | None = None,
) -> dict[str, int]:
    """Create the CMS adapter input TSV from notebook-produced cohort files."""
    cohort = load_cohort_admissions(admissions_path, limit=limit)
    secondary = _load_code_lists(diagnoses_path, cohort, "icd10_cm", exclude_principal=True)
    procedures = _load_code_lists(procedures_path, cohort, "icd10_pcs")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    missing_discharge = 0
    secondary_count = 0
    procedure_count = 0
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(INPUT_HEADER)
        for hadm_id, admission in cohort.items():
            dxes = secondary.get(hadm_id, [])
            procs = procedures.get(hadm_id, [])
            missing_discharge += not bool(admission.discharge_status)
            secondary_count += len(dxes)
            procedure_count += len(procs)
            writer.writerow(
                (
                    hadm_id,
                    admission.age,
                    admission.sex,
                    admission.discharge_status,
                    admission.principal_dx,
                    ";".join(dxes),
                    ";".join(procs),
                )
            )
    return {
        "claims": len(cohort),
        "claims_missing_discharge_status": missing_discharge,
        "secondary_diagnoses": secondary_count,
        "procedures": procedure_count,
    }


def compile_adapter(java_source: Path, classes_dir: Path, library_dir: Path) -> None:
    """Compile the Java adapter without writing build artifacts into the repository."""
    classes_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "javac",
            "--release",
            "17",
            "-cp",
            str(library_dir / "*"),
            "-d",
            str(classes_dir),
            str(java_source),
        ],
        check=True,
    )


def run_grouper(classes_dir: Path, library_dir: Path, input_path: Path, output_path: Path) -> None:
    """Run the CMS Java grouper on the prepared TSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Java separates classpath entries with ";" on Windows and ":" elsewhere.
    classpath = os.pathsep.join((str(classes_dir), str(library_dir / "*")))
    subprocess.run(
        ["java", "-cp", classpath, "CmsGrouperBatch", str(input_path), str(output_path)],
        check=True,
    )


def _quantile(sorted_values: Sequence[float], probability: float) -> float:
    if not sorted_values:
        raise ValueError("Cannot calculate a quantile of an empty sequence")
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1 - fraction) + sorted_values[upper] * fraction


def descriptive_statistics(values: Sequence[float]) -> dict[str, float | int]:
    ordered = sorted(values)
    if not ordered:
        return {"n": 0}
    mean = statistics.fmean(ordered)
    return {
        "n": len(ordered),
        "minimum": ordered[0],
        "maximum": ordered[-1],
        "range": ordered[-1] - ordered[0],
        "mean": mean,
        "median": statistics.median(ordered),
        "population_variance": statistics.pvariance(ordered),
        "sample_variance": statistics.variance(ordered) if len(ordered) > 1 else 0.0,
        "population_standard_deviation": statistics.pstdev(ordered),
        "coefficient_of_variation": statistics.pstdev(ordered) / mean if mean else 0.0,
        "p25": _quantile(ordered, 0.25),
        "p75": _quantile(ordered, 0.75),
        "p90": _quantile(ordered, 0.90),
        "p95": _quantile(ordered, 0.95),
        "p99": _quantile(ordered, 0.99),
    }


def _bin_label(lower: float, upper: float) -> str:
    return f"{lower:g}–{upper:g}" if math.isfinite(upper) else f"{lower:g}+"


def weight_bins(values: Iterable[float]) -> list[dict[str, object]]:
    counts = [0] * (len(WEIGHT_BIN_EDGES) - 1)
    for value in values:
        for index, (lower, upper) in enumerate(zip(WEIGHT_BIN_EDGES, WEIGHT_BIN_EDGES[1:])):
            if lower <= value < upper:
                counts[index] += 1
                break
    total = sum(counts)
    return [
        {
            "lower": lower,
            "upper": "" if math.isinf(upper) else upper,
            "bin": _bin_label(lower, upper),
            "count": count,
            "share": count / total if total else 0.0,
        }
        for lower, upper, count in zip(WEIGHT_BIN_EDGES, WEIGHT_BIN_EDGES[1:], counts)
    ]


def _write_csv(path: Path, rows: Sequence[Mapping[str, object]], fieldnames: Sequence[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_tsv(path: Path) -> Iterable[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle, delimiter="\t")


def _svg_histogram(
    rows: Sequence[Mapping[str, object]],
    title: str,
    subtitle: str,
    label_key: str,
    value_key: str,
    log_scale: bool = False,
) -> str:
    width, height = 1100, 650
    left, right, top, bottom = 90, 35, 95, 120
    plot_w, plot_h = width - left - right, height - top - bottom
    values = [float(row[value_key]) for row in rows]
    transformed = [math.log10(value + 1) if log_scale else value for value in values]
    maximum = max(transformed, default=1) or 1
    slot = plot_w / max(1, len(rows))
    bar_w = max(2, slot * 0.76)
    parts = [
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="42" font-size="25" font-weight="700" fill="#152238">{html.escape(title)}</text>',
        f'<text x="{left}" y="69" font-size="14" fill="#52606d">{html.escape(subtitle)}</text>',
        f'<line x1="{left}" y1="{top + plot_h}" x2="{left + plot_w}" y2="{top + plot_h}" stroke="#8795a1"/>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_h}" stroke="#8795a1"/>',
    ]
    for tick in range(6):
        y = top + plot_h - plot_h * tick / 5
        raw = (10 ** (maximum * tick / 5) - 1) if log_scale else maximum * tick / 5
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}" stroke="#e5e9ef"/>')
        parts.append(f'<text x="{left - 10}" y="{y + 5:.1f}" text-anchor="end" font-size="12" fill="#52606d">{raw:,.0f}</text>')
    for index, (row, value) in enumerate(zip(rows, transformed)):
        x = left + index * slot + (slot - bar_w) / 2
        bar_h = plot_h * value / maximum
        y = top + plot_h - bar_h
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" fill="#2c7fb8"/>')
        label = html.escape(str(row[label_key]))
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{top + plot_h + 18}" text-anchor="end" '
            f'transform="rotate(-45 {x + bar_w / 2:.1f} {top + plot_h + 18})" font-size="11" fill="#334e68">{label}</text>'
        )
    axis_label = "Admissions (log10(count + 1) scale)" if log_scale else "Admissions"
    parts.append(f'<text x="20" y="{top + plot_h / 2}" transform="rotate(-90 20 {top + plot_h / 2})" text-anchor="middle" font-size="13" fill="#334e68">{axis_label}</text>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">' + "".join(parts) + "</svg>"


def _top_drg_svg(rows: Sequence[Mapping[str, object]], n: int = 25) -> str:
    selected = list(rows[:n])[::-1]
    width, height = 1200, 900
    left, right, top, bottom = 445, 55, 85, 45
    plot_w, plot_h = width - left - right, height - top - bottom
    max_count = max((int(row["count"]) for row in selected), default=1)
    slot = plot_h / max(1, len(selected))
    parts = [
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        '<text x="45" y="40" font-size="25" font-weight="700" fill="#152238">Most frequent CMS V43 MS-DRGs</text>',
        '<text x="45" y="65" font-size="14" fill="#52606d">Successful cohort groupings; title and FY 2026 relative weight shown</text>',
    ]
    for index, row in enumerate(selected):
        y = top + index * slot
        count = int(row["count"])
        bar_w = plot_w * count / max_count
        title = str(row["title"])
        label = f'{row["drg"]} · {title[:48]} · wt {float(row["relative_weight"]):.3f}'
        parts.append(f'<text x="{left - 10}" y="{y + slot * 0.68:.1f}" text-anchor="end" font-size="11" fill="#334e68">{html.escape(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y + slot * 0.18:.1f}" width="{bar_w:.1f}" height="{slot * 0.60:.1f}" fill="#41ab5d"/>')
        parts.append(f'<text x="{left + bar_w + 7:.1f}" y="{y + slot * 0.68:.1f}" font-size="11" fill="#334e68">{count:,}</text>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">' + "".join(parts) + "</svg>"


def _format_number(value: object, digits: int = 4) -> str:
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.{digits}f}"
    return str(value)


def _report_markdown(
    summary: Mapping[str, object],
    drg_rows: Sequence[Mapping[str, object]],
    bins: Sequence[Mapping[str, object]],
) -> str:
    stats = summary["relative_weight_statistics"]
    top = drg_rows[:15]
    lines = [
        "# CMS V43 MS-DRG analysis",
        "",
        "The processed cohort can be grouped directly: it contains age, sex, UB-04 discharge status, ordered ICD-10-CM diagnoses, and ICD-10-PCS procedures. The official CMS FY 2026 V43 Java grouper was used; FY 2026 IPPS Table 5 supplies the payment relative weights.",
        "",
        "## Assumptions and interpretation",
        "",
        "- MIMIC-IV has no present-on-admission (POA) indicators, so every diagnosis is submitted as `POA=Y`. This prevents a simulated hospital-acquired-condition downgrade and means these results should not be used to study HAC payment effects.",
        "- MIMIC-IV has no separate admission-diagnosis field, so the principal diagnosis is also supplied as the admission diagnosis.",
        "- The hospital is set to CMS `NON_EXEMPT`; code-order tie-breaking and affect-DRG computation are enabled.",
        "- V43 applies FY 2026 logic to older MIMIC admissions. Code-recognition rates below quantify part of that version mismatch.",
        "- The relative weight is an index, not dollars. A weight of 2 represents roughly twice the standardized resource intensity of a weight of 1 before hospital-specific adjustments.",
        "",
        "## Coverage",
        "",
        f'- Claims submitted: **{int(summary["claims_submitted"]):,}**',
        f'- Grouper return code `OK`: **{int(summary["claims_ok"]):,}** ({float(summary["claims_ok_share"]):.2%})',
        f'- Claims with a Table 5 weight: **{int(stats["n"]):,}**',
        f'- Distinct grouped MS-DRGs with weights: **{int(summary["distinct_weighted_drgs"]):,}**',
        f'- Principal diagnoses recognized: **{float(summary["principal_diagnosis_recognition_rate"]):.2%}**',
        f'- Secondary diagnoses recognized: **{float(summary["secondary_diagnosis_recognition_rate"]):.2%}**',
        f'- Procedures recognized: **{float(summary["procedure_recognition_rate"]):.2%}**',
        f'- Exact agreement with MIMIC\'s recorded MS-DRG: **{float(summary["observed_drg_exact_agreement_rate"]):.2%}** of comparable successful claims',
        "",
        "## Relative-weight distribution",
        "",
        "| Statistic | Value |",
        "|---|---:|",
    ]
    for label, key in (
        ("Minimum", "minimum"),
        ("Maximum", "maximum"),
        ("Range", "range"),
        ("Mean", "mean"),
        ("Median", "median"),
        ("Population variance", "population_variance"),
        ("Population standard deviation", "population_standard_deviation"),
        ("25th percentile", "p25"),
        ("75th percentile", "p75"),
        ("90th percentile", "p90"),
        ("95th percentile", "p95"),
        ("99th percentile", "p99"),
    ):
        lines.append(f"| {label} | {_format_number(stats[key])} |")
    lines.extend(
        [
            "",
            "![Relative-weight histogram](relative_weight_histogram.svg)",
            "",
            "![Relative-weight histogram with logarithmic frequency axis](relative_weight_histogram_log.svg)",
            "",
            "![Most frequent DRGs](top_drg_frequencies.svg)",
            "",
            "## Most frequent grouped MS-DRGs",
            "",
            "| MS-DRG | Title | Weight | Admissions | Share |",
            "|---:|---|---:|---:|---:|",
        ]
    )
    for row in top:
        lines.append(
            f'| {row["drg"]} | {str(row["title"]).replace("|", "/")} | '
            f'{float(row["relative_weight"]):.4f} | {int(row["count"]):,} | {float(row["share"]):.2%} |'
        )
    lines.extend(
        [
            "",
            "## Files",
            "",
            "- `drg_frequencies.csv`: every weighted DRG, title, weight, count, and share.",
            "- `relative_weight_frequencies.csv`: exact relative-weight frequencies.",
            "- `relative_weight_bins.csv`: histogram bins and frequencies.",
            "- `return_code_frequencies.csv`: CMS return-code counts.",
            "- `summary.json`: all coverage and descriptive statistics.",
            "- Row-level grouper input/output remains outside the repository under `data/derived/cms_grouper/`.",
            "",
        ]
    )
    return "\n".join(lines)


def analyze_outputs(
    grouper_output_path: Path,
    admissions_path: Path,
    ms_drg_table_path: Path,
    results_dir: Path,
    preparation: Mapping[str, int] | None = None,
) -> dict[str, object]:
    """Create aggregate tables, figures, and statistics from row-level grouper output."""
    drg_table, table_metadata = load_ms_drg_table(ms_drg_table_path)
    cohort = load_cohort_admissions(admissions_path)
    drg_counts: Counter[str] = Counter()
    missing_weight_drg_counts: Counter[str] = Counter()
    return_counts: Counter[str] = Counter()
    weight_counts: Counter[float] = Counter()
    values: list[float] = []
    total = ok = weighted = exact = comparable = 0
    pdx_recognized = 0
    secondary_recognized = secondary_total = 0
    procedures_recognized = procedures_total = 0

    for row in _read_tsv(grouper_output_path):
        total += 1
        return_code = row["return_code"].strip() or "MISSING"
        return_counts[return_code] += 1
        pdx_recognized += row["pdx_recognized"].strip().lower() == "true"
        secondary_recognized += int(row["recognized_secondary_count"] or 0)
        secondary_total += int(row["total_secondary_count"] or 0)
        procedures_recognized += int(row["recognized_procedure_count"] or 0)
        procedures_total += int(row["total_procedure_count"] or 0)
        if return_code != "OK":
            continue
        ok += 1
        drg = normalize_drg(row["final_drg"])
        if drg and row["hadm_id"] in cohort:
            comparable += 1
            exact += drg == cohort[row["hadm_id"]].observed_drg
        item = drg_table.get(drg)
        if item is None or item.weight is None:
            missing_weight_drg_counts[drg or "MISSING"] += 1
            continue
        weighted += 1
        drg_counts[drg] += 1
        weight_counts[item.weight] += 1
        values.append(item.weight)

    if not values:
        raise ValueError("No successful grouper claims matched an FY 2026 Table 5 relative weight")
    stats = descriptive_statistics(values)
    drg_rows = [
        {
            "drg": drg,
            "title": drg_table[drg].title,
            "mdc": drg_table[drg].mdc,
            "type": drg_table[drg].drg_type,
            "relative_weight": drg_table[drg].weight,
            "count": count,
            "share": count / weighted,
        }
        for drg, count in sorted(drg_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    weight_rows = [
        {
            "relative_weight": weight,
            "count": count,
            "share": count / weighted,
            "distinct_drgs": sum(1 for drg in drg_counts if drg_table[drg].weight == weight),
        }
        for weight, count in sorted(weight_counts.items())
    ]
    bins = weight_bins(values)
    return_rows = [
        {"return_code": code, "count": count, "share": count / total}
        for code, count in sorted(return_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    summary: dict[str, object] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "grouper": "CMS MS-DRG V43.0 R0 Java",
        "fiscal_year": 2026,
        "poa_assumption": "All diagnoses POA=Y because MIMIC-IV does not provide POA indicators",
        "admission_diagnosis_assumption": "Principal diagnosis reused as admission diagnosis",
        "hospital_status": "NON_EXEMPT",
        "claims_submitted": total,
        "claims_ok": ok,
        "claims_ok_share": ok / total,
        "claims_with_table5_weight": weighted,
        "claims_without_table5_weight": ok - weighted,
        "claims_without_table5_weight_by_drg": dict(missing_weight_drg_counts),
        "distinct_weighted_drgs": len(drg_counts),
        "return_code_frequencies": dict(return_counts),
        "principal_diagnosis_recognition_rate": pdx_recognized / total,
        "secondary_diagnoses_recognized": secondary_recognized,
        "secondary_diagnoses_submitted": secondary_total,
        "secondary_diagnosis_recognition_rate": secondary_recognized / secondary_total if secondary_total else 0.0,
        "procedures_recognized": procedures_recognized,
        "procedures_submitted": procedures_total,
        "procedure_recognition_rate": procedures_recognized / procedures_total if procedures_total else 0.0,
        "observed_drg_comparable_claims": comparable,
        "observed_drg_exact_matches": exact,
        "observed_drg_exact_agreement_rate": exact / comparable if comparable else 0.0,
        "relative_weight_statistics": stats,
        "preparation": dict(preparation or {}),
        "table5_metadata": table_metadata,
    }

    results_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(results_dir / "drg_frequencies.csv", drg_rows, tuple(drg_rows[0].keys()))
    _write_csv(results_dir / "relative_weight_frequencies.csv", weight_rows, tuple(weight_rows[0].keys()))
    _write_csv(results_dir / "relative_weight_bins.csv", bins, ("lower", "upper", "bin", "count", "share"))
    _write_csv(results_dir / "return_code_frequencies.csv", return_rows, ("return_code", "count", "share"))
    (results_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    subtitle = f"{weighted:,} successful claims with FY 2026 Table 5 weights; POA assumed Y"
    (results_dir / "relative_weight_histogram.svg").write_text(
        _svg_histogram(bins, "FY 2026 MS-DRG relative-weight distribution", subtitle, "bin", "count"),
        encoding="utf-8", newline="\n"
    )
    (results_dir / "relative_weight_histogram_log.svg").write_text(
        _svg_histogram(
            bins,
            "FY 2026 MS-DRG relative-weight distribution (log frequency)",
            subtitle,
            "bin",
            "count",
            log_scale=True,
        ),
        encoding="utf-8", newline="\n"
    )
    (results_dir / "top_drg_frequencies.svg").write_text(_top_drg_svg(drg_rows), encoding="utf-8", newline="\n")
    (results_dir / "README.md").write_text(_report_markdown(summary, drg_rows, bins), encoding="utf-8", newline="\n")
    return summary
