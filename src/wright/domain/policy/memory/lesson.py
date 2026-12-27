"""When a batch of turns may teach something, and how much its evidence supports."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_FAILED = frozenset({"failed", "timeout", "cancelled"})


def _failed(item: Mapping[str, Any]) -> bool:
    return item.get("ok") is False or str(item.get("execution_status") or "") in _FAILED


def may_teach(turns: Sequence[tuple[str, Sequence[Mapping[str, Any]]]]) -> bool:
    """Whether to ask the model, given each turn's final status and evidence.

    Work that went straight through is already in its episode. Something to
    learn shows as a failed step, a turn that did not finish, a rejected
    completion check, or the user coming back after work was done.
    """
    worked = False
    for status, evidence in turns:
        if worked and any(item.get("kind") == "user_statement" for item in evidence):
            return True
        tools = [item for item in evidence if item.get("kind") == "tool_observation"]
        if any(_failed(item) for item in tools) or any(item.get("kind") == "verification_record" for item in evidence):
            return True
        if tools and status != "completed":
            return True
        worked = worked or bool(tools)
    return False


def supported_outcome(claimed: str, cited: Sequence[Mapping[str, Any]]) -> str:
    """Success needs a cited step that worked, or the user's word, after the last cited failure."""
    if claimed != "success":
        return claimed
    worked = seen = False
    for item in cited:
        if item.get("kind") == "tool_observation":
            seen, worked = True, item.get("ok") is True and not _failed(item)
        elif item.get("kind") == "user_statement" and seen:
            worked = True
    return "success" if worked else "uncertain"


__all__ = ["may_teach", "supported_outcome"]
