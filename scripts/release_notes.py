"""Print what CHANGELOG.md says about one version, and refuse a version that the code does not have."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def notes(version: str, changelog: str) -> str:
    found = re.search(rf"^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", changelog, re.MULTILINE | re.DOTALL)
    if found is None or not found.group(1).strip():
        raise SystemExit(f"CHANGELOG.md has nothing about {version}")
    return found.group(1).strip()


def main() -> None:
    version = sys.argv[1]
    code = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/wright/__init__.py").read_text(encoding="utf-8"))
    if code is None or code.group(1) != version:
        raise SystemExit(f"src/wright/__init__.py says {code.group(1) if code else 'nothing'}, not {version}")
    print(notes(version, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
