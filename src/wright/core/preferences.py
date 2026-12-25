"""Application preferences stored under the Wright home directory.

Interface language is process-wide UI state. It is not part of a project,
a session, or a model request.
"""

from __future__ import annotations

import json
from pathlib import Path

from .json_file import changing_json
from .paths import user_preferences_path

_KEY = "interface_language"


def load_preferences(path: Path | None = None) -> dict:
    """Return the raw preference object. Missing or unreadable files are empty."""
    target = path or user_preferences_path()
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def preference_value(key: str, path: Path | None = None):
    value = load_preferences(path).get(key)
    return value


def save_preference(key: str, value, path: Path | None = None) -> None:
    """Merge one key and replace the file atomically."""

    with changing_json(path or user_preferences_path()) as data:
        data[key] = value


__all__ = ["load_preferences", "preference_value", "save_preference"]
