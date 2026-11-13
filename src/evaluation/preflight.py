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
import os
import re
import sys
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


def display_path(path: Path, repo_root: Path) -> str:
    """``path`` relative to the repository (``../data/...`` for derived data), with forward slashes."""
    try:
        return Path(os.path.relpath(path, repo_root)).as_posix()
    except ValueError:  # different drive on Windows
        return Path(path).as_posix()


def sample_key(count: int, inputs_path: Path | None = None) -> str:
    """Fingerprint key: ``first<N>`` for the main sample, ``<folder>/first<N>`` for any other sample set."""
    folder = inputs_path.parent.name if inputs_path is not None else "llm_eval"
    return f"first{count}" if folder == "llm_eval" else f"{folder}/first{count}"


def sample_checks(
    repo_root: Path,
    samples: list[dict],
    inputs_path: Path | None = None,
    references_path: Path | None = None,
) -> list[Check]:
    """The first-N sample against its pinned fingerprints, naming the file each part was read from.

    The main sample lives directly in ``llm_eval/`` and is pinned as ``first<N>``. Another sample set, such
    as the validation-split pilot sample in ``llm_eval/val_pilot/``, is pinned as ``<folder>/first<N>``.
    """
    expected = _config(repo_root, "sample_fingerprints.json").get(sample_key(len(samples), inputs_path), {})
    actual = sample_fingerprints(samples)
    sources = {"inputs": inputs_path, "references": references_path}
    checks = []
    for part in ("inputs", "references"):
        name = f"first {len(samples)} {part}"
        if sources[part] is not None:
            name += f" from {display_path(sources[part], repo_root)}"
        checks.append(check_value("Sample", name, actual[part], expected.get(part)))
    return checks


def pinned_harnesses(repo_root: Path) -> dict[str, dict]:
    path = repo_root / "configs" / "harness_fingerprints.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def harness_checks(repo_root: Path, harness_root: Path, names: Iterable[str], current_sample_inputs) -> list[Check]:
    """Each harness against its pinned fingerprint, and against the sample on this machine.

    The folder is row-level and not in the repository, so teammates receive it separately.
    ``current_sample_inputs(n)`` returns the inputs fingerprint of the first n local samples.
    """
    from harness.code_tree import CodeTree
    from harness.store import MANIFEST, load_harness

    pinned = pinned_harnesses(repo_root)
    tree = None
    checks: list[Check] = []
    for name in names:
        directory = harness_root / name
        label = f"{name} from {display_path(directory, repo_root)}"
        if not (directory / MANIFEST).is_file():
            checks.append(Check("Harness", label, "MISSING", "get this folder from whoever generated it"))
            continue
        tree = tree or CodeTree.from_order_file(repo_root / "reference" / "icd10cm_order_2026.txt")
        harness = load_harness(directory, tree)
        checks.append(check_value("Harness", label, harness.fingerprint, pinned.get(name, {}).get("fingerprint")))
        checks.append(check_value(
            "Harness", f"{name} built for this sample", harness.sample_inputs, current_sample_inputs(len(harness.references)),
        ))
    return checks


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
    inputs_path: Path | None = None,
    references_path: Path | None = None,
) -> list[Check]:
    """Every check for one run: sources, its prompt, and its sample."""
    return (
        source_checks(repo_root, mimic_root)
        + prompt_checks(repo_root, {condition: prompt})
        + sample_checks(repo_root, samples, inputs_path, references_path)
    )


# ANSI SGR codes: green, red, yellow; bold for headings.
STATUS_COLORS = {"OK": "32", "MISMATCH": "31", "MISSING": "31", "NOT RECORDED": "33"}
BOLD = "1"


def use_color(stream=None) -> bool:
    """Color only an interactive terminal, and never when NO_COLOR is set."""
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR") or not getattr(stream, "isatty", lambda: False)():
        return False
    if os.name == "nt":
        # Turn on ANSI escape handling in the Windows console (no-op elsewhere / if unsupported).
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        except (AttributeError, OSError):
            return False
    return True


def paint(text: str, code: str, color: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if color else text


def print_report(checks: list[Check], color: bool | None = None) -> bool:
    """Print one line per check and a verdict; return True when the run may proceed."""
    color = use_color() if color is None else color
    print(paint("Preflight SHA-256 checks", BOLD, color))
    group = None
    for check in checks:
        if check.group != group:
            group = check.group
            print(f"  {paint(group, BOLD, color)}")
        detail = f"  ({check.detail})" if check.detail else ""
        status = paint(f"{check.status:<12}", STATUS_COLORS.get(check.status, BOLD), color)
        print(f"    {status} {check.name}{detail}")
    failed = [check for check in checks if not check.passed]
    unrecorded = [check for check in checks if check.status == "NOT RECORDED"]
    if failed:
        message = f"Preflight FAILED: {len(failed)} of {len(checks)} checks did not match. No requests were sent."
        print(paint(message, "1;31", color))
        return False
    note = f" ({len(unrecorded)} not recorded, so not compared)" if unrecorded else ""
    message = f"Preflight passed: {len(checks) - len(unrecorded)} of {len(checks)} checksums match{note}."
    print(paint(message, "1;33" if unrecorded else "1;32", color))
    return True
