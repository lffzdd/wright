"""Persistable identity of one shell execution.

Process handles, output buffers, and completion callbacks stay in the command
runtime. This record is the part a session may checkpoint.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

CommandDisposition = Literal[
    "running", "completed", "failed", "cancelled", "unknown"
]


# The reason kept for a command that the person stopped, not the agent.
STOPPED_BY_USER = "stopped by the user"


@dataclass
class CommandRecord:
    command_id: str
    command: str
    # What the agent said it does, for whoever watches.
    description: str = ""
    root_turn_id: str = ""
    run_id: str = ""
    created_at: float = 0.0
    started_at: float = 0.0
    ended_at: float | None = None
    returncode: int | None = None
    cancel_requested: bool = False
    cancel_reason: str = ""
    disposition: CommandDisposition = "running"

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = time.time()
        if not self.started_at:
            self.started_at = self.created_at


__all__ = ["STOPPED_BY_USER", "CommandDisposition", "CommandOutcome", "CommandRecord"]


@dataclass(frozen=True)
class CommandOutcome:
    ok: bool
    error: str = ""
    data: dict | None = None
    cancelled: bool = False
