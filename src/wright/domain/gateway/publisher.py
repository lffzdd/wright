"""Sending a branch or a pull request with the user's own sign-in."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from ..model.publication import Publication, PublicationRequest


class Publisher(Protocol):
    """``roots`` are the directories the session may use; the repository must be inside one."""

    def plan(self, request: PublicationRequest, *, cwd: Path, roots: tuple[Path, ...],
             project_root: Path | None = None) -> Publication:
        """Resolve what would be sent, without contacting anything."""
        ...

    def publish(
        self, publication: Publication, *, cwd: Path, roots: tuple[Path, ...],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> dict[str, Any]:
        """Send exactly ``publication``, or raise when the repository or remote no longer matches it."""
        ...


class AuthorizedPublicationPort(Protocol):
    """One approved push or pull request; it can send nothing else."""

    def publish(self, cancelled: Callable[[], bool]) -> dict[str, Any]: ...


__all__ = ["AuthorizedPublicationPort", "Publisher"]
