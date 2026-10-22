"""Build the LLM coding sample: model inputs and reference answers in separate files.

Used by ``notebooks/llm_sample.ipynb``.  The sample is drawn from one
patient-level split of the admissions the processing notebook marks
``in_llm_pool`` (cohort admissions whose MS-DRG has a FY weight and an unchanged
title), and is stratified by how much an admission's payment can move with one more CC/MCC.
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
    is_split_family,
    normalize_code,
    normalize_drg,
)


STRATA = ("headroom_none", "headroom_cc", "top_fragile", "top_robust", "unsplit_control")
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


def load_v43_groupable(grouper_output_path: Path, ms_drgs: Mapping[str, MsDrg]) -> set[str]:
    """Admissions whose MIMIC codes group under CMS V43 to a DRG with a FY weight.

    Reads ``run_cms_grouper.py``'s row-level output. Admissions outside this set
    (mostly principal diagnoses deleted from the code set since MIMIC was coded)
    cannot be scored, so they are not sampled and no request is spent on them.
    """
    groupable: set[str] = set()
    with grouper_output_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            item = ms_drgs.get(normalize_drg(row["final_drg"]))
            if row["return_code"] == "OK" and item is not None and item.weight is not None:
                groupable.add(row["hadm_id"])
    return groupable


def build_candidates(
    rows: Iterable[Mapping[str, str]],
    ms_drgs: Mapping[str, MsDrg],
    cc_mcc: Mapping[str, str],
    *,
    max_note_chars: int | None,
    v43_groupable: set[str] | None = None,
) -> tuple[list[Candidate], Counter[str]]:
    """Classify each admission's reference coding and keep the eligible ones.

    With ``v43_groupable``, admissions whose MIMIC codes do not group under V43 are excluded.
    """
    families = build_drg_families(ms_drgs)
    candidates: list[Candidate] = []
    excluded: Counter[str] = Counter()
    for row in rows:
        hadm_id = row["hadm_id"]
        text = row.get("text") or ""
        drg = normalize_drg(row["ms_drg"])
        item = ms_drgs.get(drg)
        if row.get("in_llm_pool") != "True":
            excluded["not_in_llm_pool"] += 1
            continue
        if v43_groupable is not None and hadm_id not in v43_groupable:
            excluded["reference_not_groupable_v43"] += 1
            continue
        if not (row.get("discharge_status") or "").strip().isdigit():
            # The grouper needs a UB-04 discharge status; 15 cohort admissions have none.
            excluded["no_discharge_status"] += 1
            continue
        if not text.strip():
            excluded["no_note_text"] += 1
            continue
        if max_note_chars and len(text) > max_note_chars:
            excluded["note_too_long"] += 1
            continue
        if item is None or item.weight is None:
            # in_llm_pool requires a weight; this only fires if a different Table 5 is passed in.
            excluded["drg_without_fy_weight"] += 1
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
                "admission_type": row["admission_type"] or None,
                "length_of_stay_days": _number(row["los_days"], float),
                "discharge_disposition": row["discharge_location"] or None,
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
