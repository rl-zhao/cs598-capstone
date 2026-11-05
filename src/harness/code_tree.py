"""The FY ICD-10-CM code set as a prefix tree, rendered as compact reference text.

Standard library only, so it also runs in the separate MedJev environment. Groups are code
prefixes ("I50", "S822"). Large categories are split into smaller prefixes, so one fracture
category cannot use up a harness's token budget. Listing one 7th-character variant cuts the
token count of injury codes by up to 95%; the header explains how to choose the others.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from data.icd10_analysis import display_code
from evaluation.code_validation import load_order_file


CHARS_PER_TOKEN = 4

REFERENCE_HEADER = """
Reference list of FY 2026 ICD-10-CM codes that may be relevant to this record. It is selected
automatically and may be incomplete or include irrelevant codes: code only what the record
supports, and you may report a valid code that is not listed. For injury and similar codes, one
7th-character variant is listed; change the final character as documented (A initial encounter,
D subsequent encounter, S sequela; fractures have more, such as B for an open fracture).
""".strip()


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


def compress_seventh(codes: list[str]) -> list[str]:
    """Keep the initial-encounter variant of each 7-character family that has one."""
    families: dict[str, list[str]] = defaultdict(list)
    for code in codes:
        families[code[:6] if len(code) == 7 else code].append(code)
    kept: list[str] = []
    for members in families.values():
        initial = [code for code in members if len(code) == 7 and code[6] == "A"]
        kept += initial[:1] or members
    return sorted(kept)


@dataclass
class CodeTree:
    entries: dict[str, tuple[bool, str]]  # code -> (billable, description)
    billable: list[str] = field(init=False)
    _members: dict[str, list[str]] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        self.billable = sorted(code for code, (is_billable, _) in self.entries.items() if is_billable)

    @classmethod
    def from_order_file(cls, path: Path) -> "CodeTree":
        return cls(load_order_file(path))

    def members(self, prefix: str) -> list[str]:
        if prefix not in self._members:
            self._members[prefix] = compress_seventh([code for code in self.billable if code.startswith(prefix)])
        return self._members[prefix]

    def line(self, code: str) -> str:
        return f"{display_code(code)} {self.entries[code][1]}"

    def title(self, prefix: str) -> str:
        entry = self.entries.get(prefix)
        return entry[1] if entry else prefix

    def leaf_groups(self, max_group_tokens: int) -> dict[str, list[str]]:
        """Prefix -> compressed codes, splitting any group larger than ``max_group_tokens``."""
        by_category: dict[str, list[str]] = defaultdict(list)
        for code in self.billable:
            by_category[code[:3]].append(code)
        leaves: dict[str, list[str]] = {}

        def visit(prefix: str, codes: list[str]) -> None:
            kept = compress_seventh(codes)
            size = sum(estimate_tokens(self.line(code)) for code in kept)
            if size <= max_group_tokens or len(prefix) >= 6:
                leaves[prefix] = kept
                return
            children: dict[str, list[str]] = defaultdict(list)
            for code in codes:
                children[code[: len(prefix) + 1]].append(code)
            for child, members in children.items():
                visit(child, members)

        for category, codes in by_category.items():
            visit(category, codes)
        return leaves

    def render(self, prefixes: list[str]) -> str:
        """Reference text for the selected groups, in code order, so rank is not revealed."""
        lines = [self.line(code) for prefix in sorted(set(prefixes)) for code in self.members(prefix)]
        return REFERENCE_HEADER + "\n\n" + "\n".join(lines)


def select_within_budget(
    scores: dict[str, float], leaves: dict[str, list[str]], tree: CodeTree, max_tokens: int,
) -> list[str]:
    """Add the highest-scoring groups, skipping any that would exceed the token budget."""
    chosen: list[str] = []
    used = estimate_tokens(REFERENCE_HEADER)
    for prefix in sorted(scores, key=lambda key: (-scores[key], key)):
        if scores[prefix] <= 0:
            break
        size = sum(estimate_tokens(tree.line(code)) for code in leaves[prefix])
        if used + size <= max_tokens:
            chosen.append(prefix)
            used += size
    return chosen
