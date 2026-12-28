"""Reading what another coding agent keeps. Nothing of it is ever changed."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..model.migration import ForeignSession, ForeignSetup, Said


class ForeignAgent(Protocol):
    # The key in commands and pages, and the name for the person.
    key: str
    name: str

    def exists(self) -> bool: ...

    def read(self, project: Path | None) -> ForeignSetup:
        """Its settings for this person and, with a ``project``, what it keeps for them there. Unreadable parts are left out."""
        ...

    def conversation(self, session: ForeignSession) -> list[Said]:
        """The conversation as it was last shown. Raises OSError or ValueError when the file cannot be used."""
        ...


__all__ = ["ForeignAgent"]
