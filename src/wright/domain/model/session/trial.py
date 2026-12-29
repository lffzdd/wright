"""The conversations on the workbench, in which a work is tried out while it is put together.

They are thrown away with the page. The id says what they are, so one that a stopped process left behind is
in no list either, and can be told from a conversation that somebody wants to keep.
"""

from __future__ import annotations

from uuid import uuid4

_PREFIX = "trial-"
_CHECK_PREFIX = f"{_PREFIX}check-"


def new_trial_session_id() -> str:
    return f"{_PREFIX}{uuid4().hex[:12]}"


def is_trial_session(session_id: str) -> bool:
    return session_id.startswith(_PREFIX)


def new_check_session_id() -> str:
    """For one question that is asked again to see what became of a work. Nobody looks on, and nothing may change."""
    return f"{_CHECK_PREFIX}{uuid4().hex[:12]}"


def is_check_session(session_id: str) -> bool:
    return session_id.startswith(_CHECK_PREFIX)


__all__ = ["is_check_session", "is_trial_session", "new_check_session_id", "new_trial_session_id"]
