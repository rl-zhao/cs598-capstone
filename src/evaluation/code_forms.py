"""Describe how an invalid ICD-10-CM code is malformed and which real codes are closest to it.

These helpers never choose a code: pipeline scoring does not repair or guess codes.
"""

from __future__ import annotations

from typing import Mapping

Order = Mapping[str, tuple[bool, str]]  # {code: (billable, long description)}, from load_order_file


def longest_valid_start(code: str, order: Order) -> str | None:
    """The longest proper start of ``code`` in the code set, of at least 3 characters."""
    for length in range(len(code) - 1, 2, -1):
        if code[:length] in order:
            return code[:length]
    return None


def classify_invalid(code: str, order: Order) -> str:
    """How a code differs from the code set; ``valid`` when it is billable."""
    if not code:
        return "blank"
    if code in order:
        return "valid" if order[code][0] else "too_short"
    start = longest_valid_start(code, order)
    if start is None:
        return "no_valid_category"
    if order[start][0]:
        return "extra_characters"
    if "X" in code[len(start):]:
        return "placeholder_where_digit_needed"
    if any(other.startswith(start + "X") for other in order):
        return "digit_where_placeholder_needed"
    return "wrong_characters"


def valid_options(code: str, order: Order) -> list[str]:
    """Billable codes around an invalid code, sorted.

    If the longest valid start is itself billable, its siblings are the useful choices, so the list
    starts one character higher, at 3 characters or more.
    """
    start = code if code in order else longest_valid_start(code, order)
    if start is None:
        return []
    if order[start][0] and len(start) > 3:
        start = start[:-1]
    return sorted(other for other, (billable, _) in order.items() if billable and other.startswith(start))
