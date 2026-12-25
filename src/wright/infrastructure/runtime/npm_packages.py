"""The packages that the user's npm downloaded before, for a project's sandboxed commands.

npm keeps each archive under its checksum, and looks there first for one a lock file names.
It checks the content again as it unpacks it.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from .project_folders import project_text

_NAMES_NPM = re.compile(r"(?<![\w.-])np[mx](?![\w.-])")
_CHECKSUM = re.compile(r'"integrity": *"(sha512|sha1)-([A-Za-z0-9+/=]+)')
CONTENT = ("_cacache", "content-v2")


def uses_npm(command: str) -> bool:
    return _NAMES_NPM.search(command) is not None


def archives_for(folders: Iterable[Path]) -> Iterator[tuple[tuple[str, ...], Path]]:
    """The archives of the user that the lock files name: where npm looks for it, and the file."""
    named = os.environ.get("npm_config_cache") or os.environ.get("NPM_CONFIG_CACHE")
    content = (Path(named) if named else Path.home() / ".npm").joinpath(*CONTENT)
    if not content.is_dir():
        return
    found = {match for folder in folders for name in ("package-lock.json", "npm-shrinkwrap.json")
             for match in _CHECKSUM.findall(project_text(folder / name))}
    for kind, encoded in sorted(found):
        try:
            digest = base64.b64decode(encoded, validate=True).hex()
        except (binascii.Error, ValueError):
            continue
        parts = (kind, digest[:2], digest[2:4], digest[4:])
        if len(digest) > 4 and (file := content.joinpath(*parts)).is_file():
            yield parts, file


__all__ = ["CONTENT", "archives_for", "uses_npm"]
