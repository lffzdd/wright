"""What a skill does, in the interface language."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .i18n import lookup, t


def localized_skills(skills: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Skill rows with the descriptions of Wright's own skills translated.

    The model reads the English text of the skill file. A skill of the same name
    that the person or a project wrote has other words and keeps them.
    """
    rows = []
    for skill in skills:
        key = f"skill.{skill['id']}"
        own = lookup("en", key) == skill["description"]
        rows.append({**skill, "description": t(key)} if own else dict(skill))
    return rows


__all__ = ["localized_skills"]
