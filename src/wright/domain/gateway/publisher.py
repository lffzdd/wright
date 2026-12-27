"""Sending a branch or a pull request with the user's own sign-in."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from ..model.publication import Publication, PublicationRequest
from ..model.pull_request import Check, PullRequest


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


class PullRequests(Protocol):
    """The pull request of the branch checked out in ``cwd``, with the user's own sign-in."""

    def find(self, *, cwd: Path, roots: tuple[Path, ...]) -> PullRequest | None:
        """The open one, else the newest that ended with what the branch has now."""
        ...

    def failure_log(self, check: Check, *, cwd: Path, roots: tuple[Path, ...]) -> str:
        """The part of a failed job's log that says why; "" when there is none to read."""
        ...

    def merge(self, pull_request: PullRequest, *, cwd: Path, roots: tuple[Path, ...]) -> None: ...

    def fetch_base(self, base: str, *, cwd: Path, roots: tuple[Path, ...]) -> None:
        """Bring the local record of a branch on ``origin`` up to date."""
        ...


class AuthorizedPublicationPort(Protocol):
    """One approved push or pull request; it can send nothing else."""

    def publish(self, cancelled: Callable[[], bool]) -> dict[str, Any]: ...


__all__ = ["AuthorizedPublicationPort", "Publisher", "PullRequests"]
