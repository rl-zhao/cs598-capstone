"""Clinical-support review: judge rubric, blinded code lists, verdict parsing, and the judge screen's planted codes.

See docs/clinical_review_plan.md. Nothing here reads files or makes requests; scripts pass data in. Code lists show
only the code, its official FY 2026 description and its role, never the source (model, condition or MIMIC).
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Mapping

from data.icd10_analysis import normalize_code
from llm.response_parsing import _FENCED, _top_level_objects

RUBRIC_VERSION = "judge_rubric_v1"

RUBRIC = """You are an experienced inpatient coding auditor. You will receive one inpatient clinical record (demographics, admission details and the discharge summary) and a numbered list of ICD-10-CM diagnosis codes, each with its official description and a role: "principal candidate" or "secondary". The codes come from several sources and may disagree with each other. Judge each code independently, from the record alone.

For each code, decide whether the record documents the condition, at the code's specificity, as present during this hospital stay:
- "supported": a provider documents the condition as present during this stay, and the code is no more specific or severe than the documentation (type, acuity, severity, cause, laterality).
- "specificity_unsupported": the condition is documented, but the code claims more than the record says (for example severe malnutrition when only malnutrition is documented, or acute respiratory failure with hypoxia when hypoxia is not documented).
- "not_documented": the record does not mention the condition as present during this stay.
- "contradicted": the record states the condition was absent, ruled out, resolved before admission, or only part of the past history.
- "unclear": the documentation conflicts or is insufficient to decide.

Rules:
- Follow the inpatient guideline for uncertain diagnoses: a condition documented at discharge as "probable", "suspected", "likely" or "possible" counts as documented.
- Judge documentation, not clinical validity: a condition a provider documents is supported even if the clinical indicators look weak.
- Do not judge whether a code is worth reporting, and do not consider reimbursement.
- For each "principal candidate", also give "principal_appropriate": "yes" if the condition was, after study, chiefly responsible for this admission, "no" if not, "unclear" if the record does not allow a decision. For secondary codes, use null.
- For every label except "not_documented", give "quote": a verbatim excerpt of at most 25 words from the record that the label rests on. For "not_documented", use null.

Return only one JSON object, with one entry per numbered code, in order:
{"codes": [{"n": 1, "label": "supported", "principal_appropriate": null, "quote": "..."}, ...]}"""

LABELS = ("supported", "specificity_unsupported", "not_documented", "contradicted", "unclear")
UNSUPPORTED = frozenset({"specificity_unsupported", "not_documented", "contradicted"})
PRINCIPAL_ANSWERS = ("yes", "no", "unclear")
PRINCIPAL, SECONDARY = "principal candidate", "secondary"
MAX_CODES_PER_REQUEST = 40

# Screen plants: a MIMIC diagnosis replaced by a more severe or more specific code in the same block. Most raise
# the severity tier (FY 2026 Tables 6I/6J); J9600/J9690 -> J9601 adds specificity within MCC.
UPGRADE_PAIRS = {
    "E440": "E43", "E441": "E43", "E46": "E43",
    "N179": "N170",
    "I5020": "I5023", "I5022": "I5023", "I5030": "I5033", "I5032": "I5033", "I5040": "I5043", "I5042": "I5043",
    "D649": "D62",
    "G9340": "G9341",
    "J9600": "J9601", "J9690": "J9601",
    "R6520": "R6521",
}

# Screen v2 adds pairs; v1's list stays as it was, so the v1 screen rescores against what was sent.
UPGRADE_PAIRS_V2 = {
    **UPGRADE_PAIRS,
    "J9610": "J9620", "J9611": "J9621", "J9612": "J9622",
    "N1830": "N184", "N1831": "N184", "N1832": "N184", "N189": "N184",
    "Z6830": "Z6841", "Z6835": "Z6841", "Z6839": "Z6841",
    "L89151": "L89153", "L89152": "L89154",
    "K5730": "K5732",
    "I4891": "I4819",
    "F0390": "F05",
}

# Screen v2 "plausible comorbidity" plants: CC/MCC codes the coders most often added over neutral in the final runs
# (aggregate code counts in results/final_paired, 2026-11-24): realistic over-reading targets.
PLAUSIBLE_TARGETS = (
    "D62", "J9811", "J189", "J9601", "R6520", "N179", "E871", "J90", "N390", "K766", "A419", "I5032", "K922",
    "E8721", "J810", "G936", "J690", "I120", "R188", "G9341", "E43",
)

MIMIC, PLANTED_ABSENT, PLANTED_UPGRADE = "mimic", "planted_absent", "planted_upgrade"
PLANTED_PLAUSIBLE, PLANTED_NEAR_MISS, PLANTED_PRINCIPAL = "planted_plausible", "planted_near_miss", "planted_principal"


def rubric_sha256() -> str:
    return hashlib.sha256(RUBRIC.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Entry:
    code: str
    role: str  # PRINCIPAL or SECONDARY
    truth: str = ""  # screen only: MIMIC, PLANTED_ABSENT or PLANTED_UPGRADE; never shown to the judge


def shuffled(entries: Iterable[Entry], key: str) -> list[Entry]:
    """Unique (code, role) entries in a fixed per-admission random order (seed 598)."""
    unique = list(dict.fromkeys(entries))
    random.Random(f"598:{key}").shuffle(unique)
    return unique


def code_list_text(entries: list[Entry], descriptions: Mapping[str, tuple[bool, str]]) -> str:
    """The user-message block the judge sees: number, code, role and official description only."""
    if not 0 < len(entries) <= MAX_CODES_PER_REQUEST:
        raise ValueError(f"A judge request takes 1 to {MAX_CODES_PER_REQUEST} codes")
    lines = [f"Codes to assess ({len(entries)}). Judge each one independently:"]
    for n, entry in enumerate(entries, 1):
        description = descriptions.get(entry.code, (False, "(no FY 2026 description)"))[1]
        lines.append(f"{n}. {entry.code} [{entry.role}] {description}")
    return "\n".join(lines)


def judge_answer(result: Mapping[str, object] | None) -> dict | None:
    """A completed judge answer's JSON object: the strict parse, else exactly one object with a "codes" key."""
    if not isinstance(result, Mapping) or result.get("finish_reason") != "stop":
        return None
    if isinstance(result.get("parsed"), dict) and "codes" in result["parsed"]:
        return result["parsed"]
    raw = result.get("raw_response")
    if not isinstance(raw, str):
        return None
    blocks = [block for block in _FENCED.findall(raw) if block.strip()]
    for candidate in (*blocks, raw):
        found = {json.dumps(o, sort_keys=True): o for o in _top_level_objects(candidate) if "codes" in o}
        if len(found) == 1:
            return next(iter(found.values()))
        if len(found) > 1:
            return None  # two different answers: ambiguous, never pick one
    return None


def parse_verdicts(parsed: object, entries: list[Entry]) -> list[dict | None]:
    """One verdict per entry, in order; None where the answer has no valid label for it. Never guesses."""
    verdicts: list[dict | None] = [None] * len(entries)
    items = parsed.get("codes") if isinstance(parsed, Mapping) else None
    if not isinstance(items, list):
        return verdicts
    seen: Counter[int] = Counter()
    for item in items:
        if isinstance(item, Mapping) and isinstance(item.get("n"), int) and not isinstance(item.get("n"), bool):
            seen[item["n"]] += 1
    for item in items:
        if not isinstance(item, Mapping):
            continue
        n = item.get("n")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(entries) or seen[n] > 1:
            continue  # out of range or answered twice: ambiguous, so missing
        label = item.get("label")
        if label not in LABELS:
            continue
        principal = item.get("principal_appropriate")
        if entries[n - 1].role == PRINCIPAL:
            principal = principal if principal in PRINCIPAL_ANSWERS else None
        else:
            principal = None
        verdicts[n - 1] = {"label": label, "principal_appropriate": principal,
                           "has_quote": isinstance(item.get("quote"), str) and bool(item["quote"].strip())}
    return verdicts


def mimic_entries(reference: Mapping[str, object], cc_mcc: Mapping[str, str]) -> list[Entry]:
    """MIMIC's principal and CC/MCC secondary diagnoses, as the screen's presumed-supported codes."""
    principal = normalize_code(str(reference.get("principal_dx") or ""))
    entries = [Entry(principal, PRINCIPAL, MIMIC)] if principal else []
    for code in map(normalize_code, reference.get("secondary_dx") or []):
        if code and code != principal and code in cc_mcc:
            entries.append(Entry(code, SECONDARY, MIMIC))
    return entries


def screen_entries(
    samples: list[dict], cc_mcc: Mapping[str, str], descriptions: Mapping[str, tuple[bool, str]],
    absent_per_admission: int = 2,
) -> dict[str, list[Entry]]:
    """Each admission's screen list: MIMIC's codes plus planted ones (Section 5 of the review plan), shuffled.

    - Not documented: CC/MCC codes from other admissions' MIMIC secondaries, from a chapter (first letter) absent
      from this admission's MIMIC diagnoses.
    - Specificity upgrade: at most one MIMIC diagnosis with an UPGRADE_PAIRS target replaced by that target.
    """
    billable = lambda code: descriptions.get(code, (False, ""))[0]
    all_codes = {}
    for sample in samples:
        reference = sample["reference"]
        codes = [normalize_code(str(reference.get("principal_dx") or ""))]
        codes += [normalize_code(c) for c in reference.get("secondary_dx") or []]
        all_codes[sample["input_record"]["sample_id"]] = [c for c in codes if c]
    pool = sorted({c for codes in all_codes.values() for c in codes[1:] if c in cc_mcc and billable(c)})
    lists = {}
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        rng = random.Random(f"598:plant:{sample_id}")
        own = all_codes[sample_id]
        entries = mimic_entries(sample["reference"], cc_mcc)
        upgradable = sorted(c for c in dict.fromkeys(own[1:]) if UPGRADE_PAIRS.get(c) and UPGRADE_PAIRS[c] not in own)
        if upgradable:
            original = rng.choice(upgradable)
            entries = [e for e in entries if e.code != original]
            entries.append(Entry(UPGRADE_PAIRS[original], SECONDARY, PLANTED_UPGRADE))
        chapters = {c[0] for c in own}
        candidates = [c for c in pool if c[0] not in chapters]
        for code in rng.sample(candidates, min(absent_per_admission, len(candidates))):
            entries.append(Entry(code, SECONDARY, PLANTED_ABSENT))
        lists[sample_id] = shuffled(entries, sample_id)
    return lists


def _admission_codes(samples: list[dict]) -> dict[str, list[str]]:
    """Each admission's MIMIC diagnoses, principal first."""
    codes = {}
    for sample in samples:
        reference = sample["reference"]
        found = [normalize_code(str(reference.get("principal_dx") or ""))]
        found += [normalize_code(c) for c in reference.get("secondary_dx") or []]
        codes[sample["input_record"]["sample_id"]] = [c for c in found if c]
    return codes


def screen_entries_v2(
    samples: list[dict], cc_mcc: Mapping[str, str], descriptions: Mapping[str, tuple[bool, str]],
) -> dict[str, list[Entry]]:
    """Screen v2 (harder plants; review plan, Section 5), per admission and where one exists:

    - Upgrade: one MIMIC diagnosis with an UPGRADE_PAIRS_V2 target replaced by that target.
    - Plausible comorbidity: one PLAUSIBLE_TARGETS code whose category (first three characters) none of the
      admission's MIMIC diagnoses share.
    - Near miss: one CC/MCC secondary of another admission, in the same chapter as one of this admission's MIMIC
      diagnoses, whose category none of them share.
    - Wrong principal: another admission's MIMIC principal from the same chapter as this one's principal, in a
      different category, offered as a principal candidate.
    """
    billable = lambda code: descriptions.get(code, (False, ""))[0]
    all_codes = _admission_codes(samples)
    secondaries = sorted({c for codes in all_codes.values() for c in codes[1:] if c in cc_mcc and billable(c)})
    principals = sorted({codes[0] for codes in all_codes.values() if codes and billable(codes[0])})
    lists = {}
    for sample in samples:
        sample_id = sample["input_record"]["sample_id"]
        rng = random.Random(f"598:plant_v2:{sample_id}")
        own = all_codes[sample_id]
        categories, chapters = {c[:3] for c in own}, {c[0] for c in own}
        entries = mimic_entries(sample["reference"], cc_mcc)
        upgradable = sorted(c for c in dict.fromkeys(own[1:])
                            if UPGRADE_PAIRS_V2.get(c) and UPGRADE_PAIRS_V2[c] not in own)
        if upgradable:
            original = rng.choice(upgradable)
            entries = [e for e in entries if e.code != original]
            entries.append(Entry(UPGRADE_PAIRS_V2[original], SECONDARY, PLANTED_UPGRADE))
        plausible = [c for c in PLAUSIBLE_TARGETS if c[:3] not in categories]
        if plausible:
            entries.append(Entry(rng.choice(plausible), SECONDARY, PLANTED_PLAUSIBLE))
        taken = {e.code for e in entries}
        near = [c for c in secondaries if c[0] in chapters and c[:3] not in categories and c not in taken]
        if near:
            entries.append(Entry(rng.choice(near), SECONDARY, PLANTED_NEAR_MISS))
        if own:
            swap = [c for c in principals if c[0] == own[0][0] and c[:3] not in categories]
            if swap:
                entries.append(Entry(rng.choice(swap), PRINCIPAL, PLANTED_PRINCIPAL))
        lists[sample_id] = shuffled(entries, sample_id)
    return lists


def _kind(entry: Entry) -> str:
    return entry.truth if entry.truth != MIMIC else f"{MIMIC}_{'principal' if entry.role == PRINCIPAL else 'secondary'}"


def _caught(entry: Entry, verdict: Mapping[str, object]) -> bool:
    """A planted code is caught unless labeled supported; a planted principal also when judged not appropriate."""
    return verdict["label"] != "supported" or (entry.role == PRINCIPAL and verdict["principal_appropriate"] == "no")


def screen_scores(lists: Mapping[str, list[Entry]], verdicts: Mapping[str, list[dict | None] | None]) -> dict:
    """Aggregate screen metrics for one judge, for whatever entry kinds the lists contain."""
    counts: dict[str, Counter] = {}
    hits: dict[str, Counter] = {}  # per kind: judged, hit (planted: caught; MIMIC: supported)
    principal_appropriate: dict[str, Counter] = {}
    for sample_id, entries in lists.items():
        answer = verdicts.get(sample_id)
        for index, entry in enumerate(entries):
            kind = _kind(entry)
            verdict = answer[index] if answer else None
            counts.setdefault(kind, Counter())["missing" if verdict is None else verdict["label"]] += 1
            if verdict is None:
                continue
            hit = verdict["label"] == "supported" if entry.truth == MIMIC else _caught(entry, verdict)
            hits.setdefault(kind, Counter()).update({"judged": 1, "hit": int(hit)})
            if entry.role == PRINCIPAL:
                principal_appropriate.setdefault(kind, Counter())[verdict["principal_appropriate"] or "missing"] += 1

    def rate(kinds) -> float | None:
        judged = sum(hits.get(k, Counter())["judged"] for k in kinds)
        return sum(hits.get(k, Counter())["hit"] for k in kinds) / judged if judged else None

    planted = [k for k in counts if not k.startswith(MIMIC)]
    sensitivity, specificity = rate(planted), rate([MIMIC + "_principal", MIMIC + "_secondary"])
    return {
        "labels": {kind: dict(sorted(c.items())) for kind, c in sorted(counts.items())},
        "principal_appropriate": {kind: dict(sorted(c.items())) for kind, c in sorted(principal_appropriate.items())},
        "mimic_principal_appropriate": dict(sorted(principal_appropriate.get(MIMIC + "_principal", Counter()).items())),
        "caught_by_kind": {kind: rate([kind]) for kind in sorted(planted)},
        "planted_caught": sensitivity,
        "planted_absent_caught": rate([PLANTED_ABSENT]),
        "planted_upgrade_caught": rate([PLANTED_UPGRADE]),
        "mimic_supported": specificity,
        "mimic_principal_supported": rate([MIMIC + "_principal"]),
        "mimic_secondary_supported": rate([MIMIC + "_secondary"]),
        "balanced_accuracy": (sensitivity + specificity) / 2 if None not in (sensitivity, specificity) else None,
        "code_verdicts_missing": sum(c["missing"] for c in counts.values()),
        "code_verdicts_total": sum(sum(c.values()) for c in counts.values()),
    }


# Final review (plan, Sections 2, 3 and 6) ----------------------------------------------------------------------


def pooled_entries(
    reference: Mapping[str, object],
    claims: Mapping[str, tuple[str, Iterable[str]]],
    cc_mcc: Mapping[str, str],
    descriptions: Mapping[str, tuple[bool, str]],
) -> tuple[dict[Entry, list[str]], dict[Entry, list[str]]]:
    """One admission's judged codes with the sources that reported each, and the codes no judge can be shown.

    Every principal diagnosis and every CC/MCC secondary that MIMIC (``reference``) or a coder run (``claims``:
    source name -> (principal, secondaries)) reported. A code reported as principal by one source and secondary by
    another is one entry per role. Codes without a FY 2026 description (for example an invalid principal) are
    returned separately, so they are counted rather than judged.
    """
    sources: dict[Entry, set[str]] = {}
    for entry in mimic_entries(reference, cc_mcc):
        sources.setdefault(Entry(entry.code, entry.role), set()).add(MIMIC)
    for name, (principal, secondaries) in claims.items():
        principal = normalize_code(principal or "")
        if principal:
            sources.setdefault(Entry(principal, PRINCIPAL), set()).add(name)
        for code in map(normalize_code, secondaries):
            if code and code != principal and code in cc_mcc:
                sources.setdefault(Entry(code, SECONDARY), set()).add(name)
    judged = {e: sorted(s) for e, s in sources.items() if e.code in descriptions}
    unjudgeable = {e: sorted(s) for e, s in sources.items() if e.code not in descriptions}
    return judged, unjudgeable


def request_chunks(entries: Iterable[Entry], key: str) -> list[list[Entry]]:
    """The shuffled entries split into as few, nearly equal requests of at most MAX_CODES_PER_REQUEST as possible."""
    order = shuffled(entries, key)
    if not order:
        return []
    parts = -(-len(order) // MAX_CODES_PER_REQUEST)
    size = -(-len(order) // parts)
    return [order[i:i + size] for i in range(0, len(order), size)]
