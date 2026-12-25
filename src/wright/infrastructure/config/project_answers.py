"""What the user answered about things a repository brings along, one file of answers per kind.

An answer belongs to one project, one name and the contents it was given for.
When the repository changes those, the answer no longer applies.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.file_lock import FileLock
from ...core.logger import get_logger
from ...core.true_paths import resolved
from .files import replace_text

logger = get_logger(__name__)
_LOCK = threading.RLock()


class ProjectAnswers:
    def __init__(self, target: Path, project_root: Path) -> None:
        self._target = target
        self._project = str(resolved(project_root))

    def answer(self, name: str, fingerprint: str) -> bool | None:
        known = self._read().get(self._project, {}).get(name)
        if not isinstance(known, Mapping) or known.get("entry") != fingerprint:
            return None
        return known.get("approved") is True

    def decide(self, name: str, fingerprint: str, approved: bool | None) -> None:
        """Remember an answer; ``None`` forgets it."""
        self._target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(self._target.with_name(f"{self._target.name}.lock")):
            projects = self._read()
            names = projects.setdefault(self._project, {})
            if approved is None:
                names.pop(name, None)
            else:
                names[name] = {"entry": fingerprint, "approved": approved}
            if not names:
                del projects[self._project]
            replace_text(self._target, json.dumps({"projects": projects}, ensure_ascii=False, indent=2) + "\n", mode=0o600)

    def _read(self) -> dict[str, dict[str, Any]]:
        """An unreadable file approves nothing."""
        if not self._target.is_file():
            return {}
        try:
            projects = json.loads(self._target.read_text(encoding="utf-8"))["projects"]
            return {str(project): dict(names) for project, names in projects.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.warning("Ignored %s, so nothing in it counts as approved: %s", self._target, exc)
            return {}


__all__ = ["ProjectAnswers"]
