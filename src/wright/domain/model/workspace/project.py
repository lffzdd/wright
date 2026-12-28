"""Logical project and execution-directory identity.

The project root owns durable Wright state.  The execution root is where an
agent actually reads and writes files and may be an isolated git worktree.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ....core.true_paths import resolved
from ..session.environment import ExecutionEnvironment


@dataclass(frozen=True)
class ProjectContext:
    project_root: Path
    execution_root: Path
    environment: ExecutionEnvironment = "local"
    base_commit: str | None = None
    branch_name: str | None = None
    # Where a worktree branched off, and where its work goes back to. None for a detached checkout.
    base_branch: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "project_root", resolved(self.project_root))
        object.__setattr__(self, "execution_root", resolved(self.execution_root))
        if self.environment not in {"local", "worktree", "copy"}:
            raise ValueError(f"unknown execution environment: {self.environment}")
        if self.environment != "local" and not self.base_commit:
            raise ValueError(f"{self.environment} environments require base_commit")

    @classmethod
    def local(cls, root: Path) -> ProjectContext:
        return cls(project_root=root, execution_root=root)
