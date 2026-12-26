"""What the user answered about things a repository brings along, one file of answers per kind.

An answer belongs to one project, one name and the contents it was given for.
When the repository changes those, the answer no longer applies.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.json_file import changing_json
from ...core.logger import get_logger
from ...core.true_paths import resolved

logger = get_logger(__name__)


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
        with changing_json(self._target) as data:
            projects = data["projects"] = _projects(data)
            names = projects.setdefault(self._project, {})
            if approved is None:
                names.pop(name, None)
            else:
                names[name] = {"entry": fingerprint, "approved": approved}
            if not names:
                del projects[self._project]

    def _read(self) -> dict[str, dict[str, Any]]:
        """An unreadable file approves nothing."""
        try:
            return _projects(json.loads(self._target.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Ignored %s, so nothing in it counts as approved: %s", self._target, exc)
            return {}


def _projects(data: object) -> dict[str, dict[str, Any]]:
    found = data.get("projects") if isinstance(data, Mapping) else None
    return {project: dict(names) for project, names in found.items() if isinstance(names, Mapping)} if isinstance(found, Mapping) else {}


__all__ = ["ProjectAnswers"]
