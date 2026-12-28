"""Directories of their own for subagents, and how their work comes back."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from ..model.workspace.project import ProjectContext


@dataclass(frozen=True)
class MergeConflict:
    """A file that changed on both sides since the subagent started."""

    path: str
    # ``both_changed``: the same lines, or files that are not text. ``deleted_here`` and ``deleted_there``:
    # one side deleted what the other changed.
    kind: Literal["both_changed", "deleted_here", "deleted_there"]
    # Whether both versions now stand in the file between conflict markers. Otherwise it was left as it was.
    marked: bool = False


@dataclass(frozen=True)
class MergeOutcome:
    # What was written or deleted; empty when nothing was changed because of ``conflicts``.
    merged: tuple[str, ...] = ()
    conflicts: tuple[MergeConflict, ...] = ()
    applied: bool = True


class AgentWorktrees(Protocol):
    def create(self, root: Path, name: str) -> ProjectContext:
        """A new worktree with everything that is in ``root`` now, committed or not."""
        ...

    def setup_command(self) -> tuple[str, str]:
        """The project's command for new worktrees and its status: none, approved, rejected or unasked."""
        ...

    def changed_files(self, context: ProjectContext) -> list[str]: ...

    def merge(self, context: ProjectContext, into: Path, *, mark_conflicts: bool) -> MergeOutcome:
        """Bring the changes of a worktree into ``into``. Without ``mark_conflicts`` a conflict changes nothing."""
        ...

    def remove(self, context: ProjectContext, *, keep_work: bool = False) -> None:
        """Remove the worktree. With ``keep_work`` its changes stay as a commit on its branch."""
        ...


__all__ = ["AgentWorktrees", "MergeConflict", "MergeOutcome"]
