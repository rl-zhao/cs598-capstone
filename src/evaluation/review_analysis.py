"""Clinical-support review analysis (docs/clinical_review_plan.md, Section 7). Aggregates only.

Pooled judge verdicts are keyed by admission, role and code, so every condition that reported a code at an
admission gets the same verdict for it. A code is unsupported when its label is ``specificity_unsupported``,
``not_documented`` or ``contradicted``. The primary rule is the majority (at least two of the three judges);
``unclear`` and a missing verdict never count as unsupported. Codes without a FY 2026 description were not judged
and are counted separately (``unjudgeable``).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from evaluation.clinical_review import PRINCIPAL, SECONDARY, UNSUPPORTED

SUPPORTED, UNSUP, UNCLEAR, MISSING, UNJUDGEABLE = "supported", "unsupported", "unclear", "missing", "unjudgeable"


def verdict_state(verdict: Mapping | None) -> str:
    """One judge's verdict collapsed to supported / unsupported / unclear / missing."""
    if verdict is None:
        return MISSING
    label = verdict.get("label")
    return UNSUP if label in UNSUPPORTED else SUPPORTED if label == SUPPORTED else UNCLEAR


def rules(judges: Sequence[str]) -> dict:
    """Decision rules over one entry's per-judge states: primary majority, then the plan's sensitivity rules."""
    built = {
        "majority": lambda s: sum(x == UNSUP for x in s) * 2 > len(s),
        "unanimous": lambda s: all(x == UNSUP for x in s),
        "any": lambda s: any(x == UNSUP for x in s),
    }
    for i, judge in enumerate(judges):
        built[judge] = (lambda k: lambda s: s[k] == UNSUP)(i)
    return built


@dataclass(frozen=True)
class Judged:
    """Every judge's state for one pooled entry, plus principal_appropriate answers (principal entries only)."""
    states: tuple[str, ...]
    appropriate: tuple[str | None, ...] = ()


class Verdicts:
    """Pooled verdicts by (admission, role, code)."""

    def __init__(self, judges: Sequence[str]):
        self.judges = tuple(judges)
        self.rules = rules(self.judges)
        self._entries: dict[tuple[str, str, str], Judged] = {}

    def add(self, hadm: str, role: str, code: str, verdicts: Sequence[Mapping | None]) -> None:
        if len(verdicts) != len(self.judges):
            raise ValueError("One verdict (or None) per judge")
        key = (hadm, role, code)
        if key in self._entries:
            raise ValueError("Entry judged twice")
        self._entries[key] = Judged(tuple(verdict_state(v) for v in verdicts),
                                    tuple((v or {}).get("principal_appropriate") for v in verdicts))

    def get(self, hadm: str, role: str, code: str) -> Judged | None:
        return self._entries.get((hadm, role, code))

    def entries(self) -> Iterable[tuple[tuple[str, str, str], Judged]]:
        return self._entries.items()

    def unsupported(self, hadm: str, role: str, code: str, rule: str = "majority") -> bool:
        judged = self.get(hadm, role, code)
        return judged is not None and self.rules[rule](judged.states)

    def principal_flagged(self, hadm: str, code: str, rule: str = "majority") -> bool:
        """Plan: the principal is unsupported, or judged not chiefly responsible (``principal_appropriate = no``)."""
        judged = self.get(hadm, PRINCIPAL, code)
        if judged is None:
            return False
        not_appropriate = tuple(UNSUP if a == "no" else MISSING if a is None else SUPPORTED for a in judged.appropriate)
        return self.rules[rule](judged.states) or self.rules[rule](not_appropriate)


def secondary_measures(hadm: str, secondaries: Iterable[str], cc_mcc: Mapping[str, str], verdicts: Verdicts,
                       rule: str = "majority") -> dict:
    """Unsupported CC/MCC secondary counts for one claim, and the codes kept for the supported-weight claim."""
    counts = Counter()
    kept = []
    for code in secondaries:
        level = cc_mcc.get(code)
        if level is None:
            kept.append(code)
            continue
        judged = verdicts.get(hadm, SECONDARY, code)
        counts["judged" if judged else UNJUDGEABLE] += 1
        if judged and verdicts.rules[rule](judged.states):
            counts[level] += 1
        else:
            kept.append(code)
    return {"unsupported": counts["MCC"] + counts["CC"], "unsupported_mcc": counts["MCC"],
            "unsupported_cc": counts["CC"], "unjudgeable": counts[UNJUDGEABLE], "cc_mcc": counts["judged"] + counts[UNJUDGEABLE],
            "kept": kept}


def added_codes(baseline: Iterable[str], treatment: Iterable[str], hadm: str, cc_mcc: Mapping[str, str],
                verdicts: Verdicts, rule: str = "majority") -> tuple[int, int]:
    """CC/MCC codes the treatment reports and the baseline does not: (added, of which unsupported)."""
    new = [c for c in set(treatment) - set(baseline) if c in cc_mcc]
    return len(new), sum(verdicts.unsupported(hadm, SECONDARY, c, rule) for c in new)


def cohen_kappa(pairs: Iterable[tuple[bool, bool]]) -> dict:
    """Cohen's kappa for two raters' binary labels (supported or not); pairs with a missing label are left out."""
    table = Counter(pairs)
    n = sum(table.values())
    if not n:
        return {"n": 0, "agreement": None, "kappa": None}
    observed = (table[(True, True)] + table[(False, False)]) / n
    a = (table[(True, True)] + table[(True, False)]) / n
    b = (table[(True, True)] + table[(False, True)]) / n
    expected = a * b + (1 - a) * (1 - b)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else None
    return {"n": n, "agreement": round(observed, 4), "kappa": round(kappa, 4) if kappa is not None else None}


def judge_agreement(verdicts: Verdicts, role: str | None = None) -> dict:
    """Pairwise kappa on supported versus not, and per-judge label shares."""
    judges = verdicts.judges
    pairs = {f"{judges[i]}-{judges[j]}": [] for i in range(len(judges)) for j in range(i + 1, len(judges))}
    shares = {judge: Counter() for judge in judges}
    for (_, entry_role, _), judged in verdicts.entries():
        if role and entry_role != role:
            continue
        for judge, state in zip(judges, judged.states):
            shares[judge][state] += 1
        for i in range(len(judges)):
            for j in range(i + 1, len(judges)):
                a, b = judged.states[i], judged.states[j]
                if MISSING not in (a, b):
                    pairs[f"{judges[i]}-{judges[j]}"].append((a == SUPPORTED, b == SUPPORTED))
    return {"kappa": {name: cohen_kappa(values) for name, values in pairs.items()},
            "label_shares": {judge: {state: round(c[state] / sum(c.values()), 4) for state in
                                     (SUPPORTED, UNSUP, UNCLEAR, MISSING)} for judge, c in shares.items() if c}}


def split(states: Sequence[str]) -> bool:
    """The judges that answered do not all agree on supported versus not."""
    present = [s for s in states if s != MISSING]
    return len({s == SUPPORTED for s in present}) > 1
