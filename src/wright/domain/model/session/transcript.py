"""What a delegated child session did, kept for display after it ends.

A child Agent runs in its own Session. While it runs, the shared control plane
points at that Session; once it ends, a copy of its records replaces the live
Session so the transcript survives as data. Nothing here goes back to a model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .conversation import MessageRecord
from .records import ToolExecutionRecord, TurnRecord


@dataclass
class DelegatedTranscript:
    """A finished child session's messages, model steps and tool calls."""

    message_records: list[MessageRecord] = field(default_factory=list)
    tool_executions: dict[str, ToolExecutionRecord] = field(default_factory=dict)
    turns: list[TurnRecord] = field(default_factory=list)

    @classmethod
    def of(cls, session: Any) -> DelegatedTranscript:
        """A copy of what the session holds now; later changes to it do not show here."""
        return cls(
            message_records=list(getattr(session, "message_records", None) or []),
            tool_executions=dict(getattr(session, "tool_executions", None) or {}),
            turns=list(getattr(session, "turns", None) or []),
        )


__all__ = ["DelegatedTranscript"]
