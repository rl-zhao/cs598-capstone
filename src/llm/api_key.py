"""Load the Lumen API key from the environment or the repository's ignored ``.env``.

An exported ``LUMEN_API_KEY`` wins. Otherwise the first ``LUMEN_API_KEY=...``
line of ``.env`` is used; its value is parsed as a literal (never evaluated by a
shell) and is never printed.
"""

from __future__ import annotations

import os
import shlex
from pathlib import Path


DEFAULT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def load_api_key(env_file: Path | None = None) -> None:
    """Set ``LUMEN_API_KEY`` in the environment, or raise if it is unavailable."""
    if os.environ.get("LUMEN_API_KEY"):
        return
    env_file = env_file or DEFAULT_ENV_FILE
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].lstrip()
            name, separator, value = line.partition("=")
            if separator and name.strip() == "LUMEN_API_KEY":
                try:
                    parts = shlex.split(value, comments=True)
                except ValueError:
                    raise ValueError("Invalid LUMEN_API_KEY assignment in local env file") from None
                if len(parts) == 1 and parts[0]:
                    os.environ["LUMEN_API_KEY"] = parts[0]
                    return
    raise RuntimeError(
        "LUMEN_API_KEY is unavailable; add LUMEN_API_KEY=... to the repository's .env or export it"
    )
