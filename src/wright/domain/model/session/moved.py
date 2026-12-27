"""A session that went on in another directory, as one message.

The model reads that the paths it knows are out of date; a page shows a line.
"""

from __future__ import annotations

import re
from pathlib import Path

SESSION_MOVED_SOURCE = "session_moved"

_PLACES = {"worktree": "a worktree of its own", "local": "the project checkout"}
_MESSAGE = re.compile(r'<session-moved to="(?P<to>worktree|local)" branch="(?P<branch>[^"]*)">')


def moved_message(environment: str, old: Path, new: Path, *, branch: str, carried: bool) -> str:
    work = "The uncommitted changes came along" if carried else "Uncommitted changes, if any, stayed in the old directory"
    return (
        f'<session-moved to="{environment}" branch="{branch}">\n'
        f"The user moved this session to {_PLACES[environment]}. It works in {new} now, no longer in {old}. {work}. "
        "Paths under the old directory in this conversation are out of date: use the same path under the new one.\n"
        "</session-moved>"
    )


def moved_fields(content: object) -> dict[str, str] | None:
    """Where a stored message says the session went, for a page."""
    match = _MESSAGE.match(content) if isinstance(content, str) else None
    return None if match is None else {"environment": match["to"], "branch": match["branch"]}


__all__ = ["SESSION_MOVED_SOURCE", "moved_fields", "moved_message"]
