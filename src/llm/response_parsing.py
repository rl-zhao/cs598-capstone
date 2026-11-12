"""Parse a model's JSON answer from its raw text (no network or model dependencies).

The strict path is the original parser: strip whitespace and one surrounding code fence, then
``json.loads``. It is always tried first, so every answer it accepted parses identically.

Only when it fails does the tolerant path look for exactly one coding object (one with a
``principal_diagnosis`` key) in the text: a complete object followed by extra text, or one
preceded by a sentence or a code fence. It never repairs invalid JSON, and it refuses text
holding two different coding objects.
"""

from __future__ import annotations

import json
import re
from typing import Mapping

PARSER_VERSION = "strict_then_single_object_v2"

_FENCED = re.compile(r"```[A-Za-z]*[ \t]*\n(.*?)```", re.DOTALL)


def _strict(text: str):
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:].lstrip()
    return json.loads(text)


def _top_level_objects(text: str) -> list[dict]:
    """Every top-level JSON object in ``text``, scanning left to right."""
    decoder = json.JSONDecoder()
    found, position = [], text.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            position = text.find("{", position + 1)
            continue
        if isinstance(value, dict):
            found.append(value)
        position = text.find("{", end)
    return found


def _tolerant(text: str) -> dict:
    blocks = [block for block in _FENCED.findall(text) if block.strip()]
    for candidate in (*blocks, text):
        # Only a coding object counts: after a broken outer object the scan can reach its nested
        # objects (e.g. {"code": ...}), which must never stand in for the answer.
        coding = [o for o in _top_level_objects(candidate) if "principal_diagnosis" in o]
        distinct = {json.dumps(o, sort_keys=True) for o in coding}
        if len(distinct) == 1:
            return coding[0]
        if len(distinct) > 1:
            raise json.JSONDecodeError("more than one coding object in the response", text, 0)
    raise json.JSONDecodeError("no complete coding object in the response", text, 0)


def parse_json_response(text: str):
    """The strict parse, or else the single JSON object the text contains."""
    try:
        return _strict(text)
    except json.JSONDecodeError:
        return _tolerant(text)


def parsed_answer(result: Mapping[str, object] | None):
    """The answer as the current parser reads it.

    A saved object is kept: the strict path is unchanged, so re-parsing would return it again.
    A saved answer that did not parse is re-parsed from its raw text, so a parser fix applies to
    responses already in a ledger without new requests.
    """
    if not isinstance(result, Mapping):
        return None
    raw = result.get("raw_response")
    if isinstance(result.get("parsed"), dict) or not isinstance(raw, str):
        return result.get("parsed")
    try:
        return parse_json_response(raw)
    except json.JSONDecodeError:
        return None


def recovered_by_parser(result: Mapping[str, object] | None) -> bool:
    """True when the saved ``parsed`` was missing and the current parser reads the raw text."""
    return (isinstance(result, Mapping) and not isinstance(result.get("parsed"), dict)
            and isinstance(parsed_answer(result), dict))
