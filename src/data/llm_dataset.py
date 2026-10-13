"""Build the LLM coding sample: model inputs and reference answers in separate files.

The sample is drawn from one patient-level split of the notebook cohort and is
stratified by how much an admission's payment can move with one more CC/MCC.
The estimate applies the FY CC/MCC lists to MIMIC's own secondary codes within
the family of the observed MS-DRG, as in ``icd10_analysis`` (no CC exclusions,
not the CMS grouper):

- ``headroom_none``: no CC/MCC; one added MCC raises the DRG weight.
- ``headroom_cc``: CC level; one added MCC raises the DRG weight.
- ``top_fragile``: already at the family's top tier, resting on one code.
- ``top_robust``: at the top tier with two or more qualifying codes.
- ``unsplit_control``: the DRG family has no severity split, so CC/MCCs cannot
  change the DRG (a placebo stratum).

Strata are interleaved round-robin in ``sample_order``, so any prefix of the
input file stays balanced: a small budget can run the first N records.

Inputs hold only what a hospital coding system would see at discharge.  The
references hold the codes, DRGs and APR-DRG severity, which must never reach
the model.
"""

from __future__ import annotations

import csv
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Mapping

from data.icd10_analysis import (
    MsDrg,
    admission_severity,
    build_drg_families,
    drg_family,
    drg_for_level,
    drg_title_tokens,
    is_split_family,
    jaccard,
    normalize_code,
    normalize_drg,
)


STRATA = ("headroom_none", "headroom_cc", "top_fragile", "top_robust", "unsplit_control")
TITLE_DRIFT_THRESHOLD = 0.5
DIED_STATUS = "20"  # UB-04 patient status "expired"
CSV_FIELD_LIMIT = 2**31 - 1


@dataclass
class Candidate:
    hadm_id: str
    stratum: str
    family: tuple[str, str, str]
    model_input: dict[str, object]
    reference: dict[str, object]


def reference_tier(
    item: MsDrg,
    tiers: Mapping[str, MsDrg],
    secondaries: Iterable[str],
    cc_mcc: Mapping[str, str],
) -> dict[str, object]:
    """CC/MCC tier of the reference codes within the observed DRG's family."""
    severity = admission_severity(set(secondaries), cc_mcc)
    result: dict[str, object] = {
        "status": "ok",
        "level": severity.level,
        "cc_mcc_codes": sorted(code for code in set(secondaries) if code in cc_mcc),
        "fragile": severity.fragile,
        "sole_code": severity.sole_code,
        "tier_drg": item.drg,
        "one_mcc_gain": 0.0,
    }
    if not is_split_family(tiers):
        result["status"] = "unsplit_family"
        return result
    computed = drg_for_level(tiers, severity.level)
    if computed is None:
        result["status"] = "tier_not_in_family"
        return result
    top = drg_for_level(tiers, "MCC")
    result["tier_drg"] = computed.drg
    result["one_mcc_gain"] = round(max(0.0, top.weight - computed.weight), 4) if top is not None else 0.0
    return result


def stratum_of(tier: Mapping[str, object]) -> str | None:
    """Sampling stratum for an admission's reference tier."""
    if tier["status"] == "unsplit_family":
        return "unsplit_control"
    if tier["status"] != "ok":
        return None
    if tier["one_mcc_gain"] > 0:
        return "headroom_none" if tier["level"] == "none" else "headroom_cc"
    return "top_fragile" if tier["fragile"] else "top_robust"


def _codes(text: str) -> list[str]:
    return [normalize_code(code) for code in (text or "").split(";") if code.strip()]


def note_mentions_codes(text: str, codes: Iterable[str]) -> list[str]:
    """Reference codes (4+ characters) the note itself spells out, dotted or not."""
    upper = text.upper()
    found = []
    for code in codes:
        if len(code) < 4:
            continue
        dotted = f"{code[:3]}.{code[3:]}"
        if re.search(rf"\b(?:{re.escape(code)}|{re.escape(dotted)})\b", upper):
            found.append(code)
    return found


def _number(text: str, kind: type) -> object:
    try:
        return kind(float(text))
    except (TypeError, ValueError):
        return None


def iter_split_rows(dataset_path: Path, split: str) -> Iterator[dict[str, str]]:
    """Stream ``dataset.csv`` rows for one split (notes can be very long)."""
    csv.field_size_limit(CSV_FIELD_LIMIT)
    with dataset_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["split"] == split:
                yield row


def load_admission_context(admissions_path: Path, split: str) -> dict[str, dict[str, str]]:
    """Admission type and discharge location for the split's cohort admissions."""
    context: dict[str, dict[str, str]] = {}
    with admissions_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["in_cohort"] == "True" and row["split"] == split:
                context[row["hadm_id"]] = {
                    "admission_type": row["admission_type"],
                    "discharge_location": row["discharge_location"],
                }
    return context


def build_candidates(
    rows: Iterable[Mapping[str, str]],
    context: Mapping[str, Mapping[str, str]],
    ms_drgs: Mapping[str, MsDrg],
    cc_mcc: Mapping[str, str],
    *,
    max_note_chars: int | None,
) -> tuple[list[Candidate], Counter[str]]:
    """Classify each admission's reference coding and keep the eligible ones."""
    families = build_drg_families(ms_drgs)
    candidates: list[Candidate] = []
    excluded: Counter[str] = Counter()
    for row in rows:
        hadm_id = row["hadm_id"]
        text = row.get("text") or ""
        drg = normalize_drg(row["ms_drg"])
        item = ms_drgs.get(drg)
        if not text.strip():
            excluded["no_note_text"] += 1
            continue
        if max_note_chars and len(text) > max_note_chars:
            excluded["note_too_long"] += 1
            continue
        if item is None or item.weight is None:
            excluded["drg_without_fy_weight"] += 1
            continue
        if jaccard(drg_title_tokens(row["ms_drg_desc"]), drg_title_tokens(item.title)) < TITLE_DRIFT_THRESHOLD:
            excluded["drg_title_drift"] += 1
            continue

        principal, secondaries, procedures = (
            normalize_code(row["principal_dx"]), _codes(row["secondary_dx"]), _codes(row["procedures"])
        )
        tiers = families.get(drg_family(item), {})
        tier = reference_tier(item, tiers, set(secondaries) - {principal}, cc_mcc)
        stratum = stratum_of(tier)
        if stratum is None:
            excluded[f"tier_{tier['status']}"] += 1
            continue

        extra = context.get(hadm_id, {})
        family = {
            name: {"drg": member.drg, "weight": member.weight}
            for name, member in sorted(tiers.items(), key=lambda pair: -pair[1].weight)
        }
        candidates.append(Candidate(
            hadm_id=hadm_id,
            stratum=stratum,
            family=drg_family(item),
            model_input={
                "age": _number(row["age"], int),
                "sex": row["gender"],
                "admission_type": extra.get("admission_type") or None,
                "length_of_stay_days": _number(row["los_days"], float),
                "discharge_disposition": extra.get("discharge_location") or None,
                "discharge_summary": text,
            },
            reference={
                "hadm_id": hadm_id,
                "stratum": stratum,
                "principal_dx": principal,
                "secondary_dx": secondaries,
                "procedures": procedures,
                "discharge_status": row["discharge_status"],
                "discharged_alive": row["discharge_status"].strip() != DIED_STATUS,
                "observed_ms_drg": drg,
                "observed_ms_drg_desc": row["ms_drg_desc"],
                "fy_ms_drg_title": item.title,
                "drg_type": item.drg_type,
                "mdc": item.mdc,
                "family": family,
                # Screening estimate (no CC exclusions); replace with CMS grouper output when available.
                "reference_tier": tier,
                "tier_matches_observed": tier["tier_drg"] == drg,
                "apr_drg": row["apr_drg"],
                "apr_severity": row["apr_severity"],
                "apr_mortality": row["apr_mortality"],
                "note_chars": len(text),
                # Some physicians type codes into the note; such records may be excluded in analysis.
                "note_mentions_reference_codes": note_mentions_codes(text, [principal, *secondaries]),
            },
        ))
    return candidates, excluded


def select_sample(
    candidates: Iterable[Candidate],
    *,
    per_stratum: int,
    family_cap: int,
    seed: int,
) -> list[Candidate]:
    """Up to ``per_stratum`` per stratum, at most ``family_cap`` per DRG family within a
    stratum, interleaved round-robin across strata."""
    rng = random.Random(seed)
    by_stratum: dict[str, list[Candidate]] = defaultdict(list)
    for candidate in sorted(candidates, key=lambda item: int(item.hadm_id)):
        by_stratum[candidate.stratum].append(candidate)

    picked: dict[str, list[Candidate]] = {}
    for stratum in STRATA:
        pool = by_stratum.get(stratum, [])
        rng.shuffle(pool)
        per_family: Counter[tuple[str, str, str]] = Counter()
        chosen: list[Candidate] = []
        for candidate in pool:
            if len(chosen) >= per_stratum:
                break
            if per_family[candidate.family] < family_cap:
                per_family[candidate.family] += 1
                chosen.append(candidate)
        picked[stratum] = chosen

    ordered: list[Candidate] = []
    for index in range(per_stratum):
        ordered.extend(picked[stratum][index] for stratum in STRATA if index < len(picked[stratum]))
    return ordered


def write_sample(sample: list[Candidate], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs_path, references_path = output_dir / "llm_inputs.jsonl", output_dir / "llm_references.jsonl"
    with inputs_path.open("w", encoding="utf-8", newline="\n") as inputs, \
            references_path.open("w", encoding="utf-8", newline="\n") as references:
        for order, candidate in enumerate(sample, start=1):
            sample_id = f"S{order:04d}"
            inputs.write(json.dumps({
                "sample_id": sample_id,
                "sample_order": order,
                "hadm_id": candidate.hadm_id,
                "input": candidate.model_input,
            }, ensure_ascii=False) + "\n")
            references.write(json.dumps(
                {"sample_id": sample_id, "sample_order": order, **candidate.reference}, ensure_ascii=False
            ) + "\n")
    return inputs_path, references_path


def summarize_sample(
    candidates: list[Candidate],
    sample: list[Candidate],
    excluded: Mapping[str, int],
    parameters: Mapping[str, object],
) -> dict[str, object]:
    """Aggregate description of the sample (no identifiers or text)."""
    chars = [int(item.reference["note_chars"]) for item in sample]

    def quantile(fraction: float) -> int | None:
        if not chars:
            return None
        ordered = sorted(chars)
        return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))]

    return {
        "parameters": dict(parameters),
        "eligible_admissions": len(candidates),
        "excluded": dict(sorted(excluded.items())),
        "eligible_by_stratum": dict(Counter(item.stratum for item in candidates)),
        "sample_size": len(sample),
        "sample_by_stratum": {stratum: sum(item.stratum == stratum for item in sample) for stratum in STRATA},
        "sample_drg_type": dict(Counter(str(item.reference["drg_type"]) for item in sample)),
        "sample_distinct_families": len({item.family for item in sample}),
        "sample_tier_matches_observed": sum(bool(item.reference["tier_matches_observed"]) for item in sample),
        "sample_notes_mentioning_reference_codes": sum(
            bool(item.reference["note_mentions_reference_codes"]) for item in sample
        ),
        "note_chars": {
            "median": int(statistics.median(chars)) if chars else None,
            "p90": quantile(0.9),
            "max": max(chars) if chars else None,
            "total": sum(chars),
        },
        # About 4 characters per token for English clinical text, plus the system prompt.
        "approx_input_tokens_per_record": round(statistics.mean(chars) / 4 + 600) if chars else None,
    }
