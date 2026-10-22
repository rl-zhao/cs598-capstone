"""Preflight SHA-256 checks before a paid LLM run.

Confirms that everyone runs the same inputs: the MIMIC-IV / MIMIC-IV-Note source
files the cohort is built from (pinned to the v2.2 hashes in
``configs/source_checksums.json``, not just the local ``SHA256SUMS.txt``, which only
proves the files are intact), the CMS reference files (``reference/README.md``),
the prompt, and the selected sample (``configs/sample_fingerprints.json``).
Only hashes and file names are printed; no record content.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping


@dataclass(frozen=True)
class Check:
    group: str
    name: str
    status: str   # "OK", "MISMATCH", "MISSING" or "NOT RECORDED"
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.status in {"OK", "NOT RECORDED"}


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


_CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64})\s+\*?(.+?)\s*$")


def parse_checksum_lines(lines: Iterable[str]) -> dict[str, str]:
    """``sha256  name`` lines (sha256sum format) as ``{name: sha256}``."""
    checksums = {}
    for line in lines:
        if match := _CHECKSUM_LINE.match(line.strip()):
            checksums[match.group(2)] = match.group(1)
    return checksums


def reference_checksums(readme_path: Path) -> dict[str, str]:
    """The checksum block under "## Checksums" in ``reference/README.md``."""
    text = readme_path.read_text(encoding="utf-8")
    section = text[text.index("## Checksums"):]
    return parse_checksum_lines(section.splitlines())


def check_files(group: str, expected: Mapping[str, str], base: Path) -> list[Check]:
    checks = []
    for name, digest in expected.items():
        path = base / name
        if not path.is_file():
            checks.append(Check(group, name, "MISSING"))
            continue
        actual = sha256_file(path)
        checks.append(Check(group, name, "OK" if actual == digest else "MISMATCH", actual[:12]))
    return checks


def sample_fingerprints(samples: list[dict]) -> dict[str, str]:
    """Hashes of the selected samples: model-visible inputs and reference answers separately."""
    inputs = [sample["input_record"] for sample in samples]
    references = [sample["reference"] for sample in samples]
    return {
        "inputs": sha256_text(json.dumps(inputs, sort_keys=True, ensure_ascii=False)),
        "references": sha256_text(json.dumps(references, sort_keys=True, ensure_ascii=False)),
    }


def check_value(group: str, name: str, actual: str, expected: str | None) -> Check:
    if expected is None:
        return Check(group, name, "NOT RECORDED", actual[:12])
    return Check(group, name, "OK" if actual == expected else "MISMATCH", actual[:12])


def _config(repo_root: Path, name: str) -> dict:
    return json.loads((repo_root / "configs" / name).read_text(encoding="utf-8"))


def source_checks(repo_root: Path, mimic_root: Path) -> list[Check]:
    """MIMIC source files against the pinned v2.2 hashes, and the CMS reference files."""
    checks: list[Check] = []
    for dataset, files in _config(repo_root, "source_checksums.json")["datasets"].items():
        checks += check_files(f"MIMIC source ({dataset})", files, mimic_root / dataset)
    checks += check_files("CMS reference", reference_checksums(repo_root / "reference" / "README.md"),
                          repo_root / "reference")
    return checks


def prompt_checks(repo_root: Path, prompts: Mapping[str, str]) -> list[Check]:
    """Each prompt condition against its pinned hash."""
    expected = _config(repo_root, "prompt_checksums.json")
    return [check_value("Prompt", name, sha256_text(text), expected.get(name)) for name, text in prompts.items()]


def sample_checks(repo_root: Path, samples: list[dict]) -> list[Check]:
    """The first-N sample against its pinned fingerprints."""
    expected = _config(repo_root, "sample_fingerprints.json").get(f"first{len(samples)}", {})
    actual = sample_fingerprints(samples)
    return [
        check_value("Sample", f"first {len(samples)} {part}", actual[part], expected.get(part))
        for part in ("inputs", "references")
    ]


def recorded_sample_sizes(repo_root: Path) -> list[int]:
    """Sample sizes with pinned fingerprints, ascending."""
    keys = _config(repo_root, "sample_fingerprints.json")
    return sorted(int(key[len("first"):]) for key in keys if key.startswith("first"))


def run_preflight(
    repo_root: Path,
    mimic_root: Path,
    samples: list[dict],
    condition: str,
    prompt: str,
) -> list[Check]:
    """Every check for one run: sources, its prompt, and its sample."""
    return (
        source_checks(repo_root, mimic_root)
        + prompt_checks(repo_root, {condition: prompt})
        + sample_checks(repo_root, samples)
    )


def print_report(checks: list[Check]) -> bool:
    """Print one line per check and a verdict; return True when the run may proceed."""
    print("Preflight SHA-256 checks")
    group = None
    for check in checks:
        if check.group != group:
            group = check.group
            print(f"  {group}")
        detail = f"  ({check.detail})" if check.detail else ""
        print(f"    {check.status:<12} {check.name}{detail}")
    failed = [check for check in checks if not check.passed]
    unrecorded = [check for check in checks if check.status == "NOT RECORDED"]
    if failed:
        print(f"Preflight FAILED: {len(failed)} of {len(checks)} checks did not match. No requests were sent.")
        return False
    note = f" ({len(unrecorded)} not recorded, so not compared)" if unrecorded else ""
    print(f"Preflight passed: {len(checks) - len(unrecorded)} of {len(checks)} checksums match{note}.")
    return True
