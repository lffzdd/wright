"""Registered project directories.

The selected id is a UI preference. It is not the process working directory
and it is not the execution root of a running session.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .json_file import changing_json
from .paths import project_id, workspace_registry_path


def load_registry(path: Path | None = None) -> dict:
    target = path or workspace_registry_path()
    try:
        return _registry(json.loads(target.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return _registry(None)


@contextmanager
def changing_registry(path: Path | None = None) -> Iterator[dict]:
    """The registry, to be changed in place. Another process that changes it waits."""
    with changing_json(path or workspace_registry_path()) as data:
        data.update(_registry(data))
        yield data


def _registry(data: object) -> dict:
    data = data if isinstance(data, dict) else {}
    projects = data.get("projects")
    return {
        "selected_project_id": data.get("selected_project_id"),
        "projects": [item for item in projects if isinstance(item, dict)] if isinstance(projects, list) else [],
    }


def identity_for(root: Path) -> str:
    return project_id(root)


__all__ = ["changing_registry", "identity_for", "load_registry"]
