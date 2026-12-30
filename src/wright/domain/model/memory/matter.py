"""Matters: what the user has under way and has not finished.

A fact stays true until something replaces it and an episode never changes. A
matter does change: it says how far something has got, and it ends. One is kept
per undertaking and rewritten as it moves on.

Nothing acts on a matter. What has to happen at a time is a schedule.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any, Literal

# put_away: nothing was heard of it for a long time. It can still be found, and opens again when it moves.
MatterStatus = Literal["open", "done", "put_away"]
MATTER_STATUSES = ("open", "done", "put_away")

MATTER_ID_RE = re.compile(r"m-[0-9a-f]{16}")
MAX_MATTER_TITLE_CHARS = 200
MAX_MATTER_TEXT_CHARS = 600
MAX_MATTER_SOURCES = 40


class MatterError(ValueError):
    pass


def _text(value: Any, name: str, limit: int, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise MatterError(f"{name} must be a string")
    text = " ".join(value.split())
    if required and not text:
        raise MatterError(f"{name} is empty")
    if len(text) > limit:
        raise MatterError(f"{name} is longer than {limit} characters")
    return text


@dataclass(frozen=True)
class Matter:
    id: str
    space_id: str
    title: str
    # How far it is, and what is left to do. Each is the whole of it now, not an addition to what it said before.
    progress: str = ""
    next_step: str = ""
    status: MatterStatus = "open"
    created_at: str = ""
    updated_at: str = ""
    # Episode ids and session locators, as for facts.
    sources: tuple[str, ...] = field(default=())
    revision: int = 1

    @property
    def is_open(self) -> bool:
        return self.status == "open"

    @property
    def text(self) -> str:
        return " ".join(part for part in (self.title, self.progress, self.next_step) if part)

    def evolve(self, **changes: Any) -> Matter:
        return Matter.from_dict(replace(self, **changes).to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "space_id": self.space_id,
            "title": self.title,
            "progress": self.progress,
            "next_step": self.next_step,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "sources": list(self.sources),
            "revision": self.revision,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Matter:
        if not isinstance(value, dict):
            raise MatterError("matter must be an object")
        matter_id = value.get("id")
        if not isinstance(matter_id, str) or MATTER_ID_RE.fullmatch(matter_id) is None:
            raise MatterError("invalid matter id")
        status = value.get("status", "open")
        if status not in MATTER_STATUSES:
            raise MatterError(f"invalid status: {status!r}")
        space_id = value.get("space_id")
        if not isinstance(space_id, str) or not space_id:
            raise MatterError("a matter needs a space")
        sources = value.get("sources") or []
        if not isinstance(sources, (list, tuple)) or not all(isinstance(item, str) for item in sources):
            raise MatterError("invalid sources")
        revision = value.get("revision", 1)
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise MatterError("invalid revision")
        return cls(
            id=matter_id,
            space_id=space_id,
            title=_text(value.get("title"), "title", MAX_MATTER_TITLE_CHARS, required=True),
            progress=_text(value.get("progress", ""), "progress", MAX_MATTER_TEXT_CHARS),
            next_step=_text(value.get("next_step", ""), "next_step", MAX_MATTER_TEXT_CHARS),
            status=status,
            created_at=str(value.get("created_at") or ""),
            updated_at=str(value.get("updated_at") or ""),
            # The newest say where it stands now.
            sources=tuple(dict.fromkeys(sources))[-MAX_MATTER_SOURCES:],
            revision=revision,
        )


__all__ = [
    "MATTER_ID_RE",
    "MATTER_STATUSES",
    "MAX_MATTER_TEXT_CHARS",
    "MAX_MATTER_TITLE_CHARS",
    "Matter",
    "MatterError",
    "MatterStatus",
]
