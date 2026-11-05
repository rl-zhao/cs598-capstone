"""Pre-generated harnesses: what is shown to the model is generated once and shared.

Not everyone has a GPU, so one person generates a harness and passes the folder to teammates.
Which groups were selected for an admission reveals something about its note, so the folder is
row-level data and stays in ``../data/derived/llm_eval/harness/<name>/``. Only its fingerprint is
committed (``configs/harness_fingerprints.json``). The fingerprint covers the exact reference text
each sample receives and the sample it was built for, so a changed selection, renderer, code set
or sample is caught by the preflight.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from harness.code_tree import CodeTree


SELECTIONS = "selections.jsonl"
MANIFEST = "harness_manifest.json"


@dataclass(frozen=True)
class Harness:
    name: str
    fingerprint: str
    sample_inputs: str
    references: dict[str, str]  # sample_id -> reference text sent to the model


def fingerprint(sample_inputs: str, references: dict[str, str]) -> str:
    payload = {"sample_inputs": sample_inputs, "references": references}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def write_harness(
    directory: Path, name: str, selections: dict[str, list[str]], tree: CodeTree,
    sample_inputs: str, selector: str, settings: dict,
) -> Harness:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / SELECTIONS).open("w", encoding="utf-8", newline="\n") as handle:
        for sample_id, groups in selections.items():
            handle.write(json.dumps({"sample_id": sample_id, "groups": sorted(groups)}) + "\n")
    harness = load_selections(directory, name, tree, sample_inputs)
    manifest = {
        "name": name, "selector": selector, "settings": settings, "admissions": len(selections),
        "sample_inputs": sample_inputs, "fingerprint": harness.fingerprint,
    }
    (directory / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return harness


def load_selections(directory: Path, name: str, tree: CodeTree, sample_inputs: str) -> Harness:
    references: dict[str, str] = {}
    with (directory / SELECTIONS).open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            references[row["sample_id"]] = tree.render(row["groups"])
    return Harness(name, fingerprint(sample_inputs, references), sample_inputs, references)


def load_harness(directory: Path, tree: CodeTree) -> Harness:
    """Load a harness folder, rendering the reference text from the selections and repo code set."""
    manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    return load_selections(directory, manifest["name"], tree, manifest["sample_inputs"])


def pin(repo_root: Path, harness: Harness, admissions: int, selector: str) -> None:
    path = repo_root / "configs" / "harness_fingerprints.json"
    pinned = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    pinned[harness.name] = {
        "fingerprint": harness.fingerprint, "sample_inputs": harness.sample_inputs,
        "admissions": admissions, "selector": selector,
    }
    path.write_text(json.dumps(pinned, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
