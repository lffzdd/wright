"""The side conversations of a session: sessions of their own that can see the main one.

Their ids are made from the id of the main session, so no record has to name
the other.
"""

from __future__ import annotations

import re
from uuid import uuid4

# The first one of a session once had no part of its own after the word.
_SIDE = re.compile(r"(?P<main>.+)-side(?:-[0-9a-f]{8})?")

# What a side conversation holds of the main one. The model reads it; it is
# neither shown nor counted as the user's words here.
MAIN_CONVERSATION_SOURCE = "main_conversation"


def new_side_session_id(session_id: str) -> str:
    return f"{session_id}-side-{uuid4().hex[:8]}"


def is_side_session(session_id: str) -> bool:
    return _SIDE.fullmatch(session_id) is not None


def main_session_id(session_id: str) -> str:
    """The session whose side conversation this is; empty for any other session."""
    found = _SIDE.fullmatch(session_id)
    return found["main"] if found else ""


__all__ = ["MAIN_CONVERSATION_SOURCE", "is_side_session", "main_session_id", "new_side_session_id"]
