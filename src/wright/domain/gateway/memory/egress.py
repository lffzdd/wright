"""Port for the egress check the tool dispatcher runs before a call leaves the machine."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from ...model.memory import EgressVerdict, Push, UnpushedCommits


class IEgressGuard(Protocol):
    def inspect_call(
        self,
        *,
        tool_name: str,
        operations: Sequence[str],
        arguments: Mapping[str, Any],
        write_paths: Sequence[str],
        project_root: str,
        session: Any,
        cwd: str = "",
    ) -> EgressVerdict:
        """Return allow / ask / reject. Must not raise; an internal failure is "ask"."""
        ...


class ReadUnpushed(Protocol):
    def __call__(self, folder: Path, push: Push) -> UnpushedCommits:
        """The commits of ``push`` that no remote has yet. Raises ``OSError`` when they cannot be read."""
        ...


__all__ = ["IEgressGuard", "ReadUnpushed"]
