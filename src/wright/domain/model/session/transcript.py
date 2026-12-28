"""What a delegated child session did, kept for display after it ends.

A child Agent runs in its own Session. While it runs, the shared control plane
points at that Session; once it ends, a copy of its records replaces the live
Session so the transcript survives as data. A child that gets another message
goes on from this copy, in a new Session.
"""

from __future__ import annotations

import re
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
    # Where its commands ran last.
    cwd: str = ""

    @classmethod
    def of(cls, session: Any) -> DelegatedTranscript:
        """A copy of what the session holds now; later changes to it do not show here."""
        return cls(
            message_records=list(getattr(session, "message_records", None) or []),
            tool_executions=dict(getattr(session, "tool_executions", None) or {}),
            turns=list(getattr(session, "turns", None) or []),
            cwd=str(session.get_cwd()) if hasattr(session, "get_cwd") else str(getattr(session, "cwd", "") or ""),
        )


__all__ = ["DelegatedTranscript"]


_NOTE = re.compile(r"\A<worktree>\n.*?\n</worktree>\n\n", re.DOTALL)


def worktree_note(text: str) -> str:
    """What a subagent is told of the directory it works in, before the words of whoever asked."""
    return f"<worktree>\n{text.strip()}\n</worktree>\n\n"


def without_worktree_note(text: str) -> str:
    return _NOTE.sub("", text)
