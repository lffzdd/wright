"""Runtime inputs, apart from the assembly so that parsing a command line stays light."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..permission.start import StartPermissions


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
    # What the command line allows and refuses. Never saved with the session.
    start: StartPermissions | None = None
    # Servers the client of this one session supplied, in mcp.json form. Never saved.
    mcp_servers: Mapping[str, dict[str, Any]] = field(default_factory=dict, repr=False)


__all__ = ["RuntimeConfig"]
