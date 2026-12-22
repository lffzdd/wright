"""Runtime inputs, apart from the assembly so that parsing a command line stays light."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimeConfig:
    """Explicit runtime inputs shared by CLI, TUI and Web assembly."""

    workspace: Path | None = None
    resume: str | None = None
    continue_latest: bool = False
    no_session_persistence: bool = False
    hooks_config: Path | None = None
    model: str | None = None
    transport: str | None = None
    trust_project_mcp: bool = False
    with_rag: bool = False
    mode: str = "coding"
    execution_mode: str | None = None


__all__ = ["RuntimeConfig"]
