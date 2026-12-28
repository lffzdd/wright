"""A conversation that began in another coding agent, as one message at the end of what was taken over.

The model reads what the history is; a page shows a line.
"""

from __future__ import annotations

import re

SESSION_IMPORTED_SOURCE = "session_imported"

_MESSAGE = re.compile(r'<session-imported from="(?P<tool>[^"]*)">')


def imported_message(tool: str) -> str:
    return (
        f'<session-imported from="{tool}">\n'
        f"Everything above happened in {tool}, and the user goes on in Wright now. The tools named there are {tool}'s: use the "
        "ones you have. Files may have changed since, so read them again before you rely on what they held.\n"
        "</session-imported>"
    )


def imported_from(content: object) -> str:
    """The tool a stored message names, for a page."""
    match = _MESSAGE.match(content) if isinstance(content, str) else None
    return match["tool"] if match else ""


__all__ = ["SESSION_IMPORTED_SOURCE", "imported_from", "imported_message"]
