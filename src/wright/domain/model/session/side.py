"""The side conversation of a session: a session of its own that can see the main one.

Its id is made from the id of the main session, so there is one for each and no
record has to name the other.
"""

from __future__ import annotations

_SUFFIX = "-side"

# What the side conversation holds of the main one. The model reads it; it is
# neither shown nor counted as the user's words here.
MAIN_CONVERSATION_SOURCE = "main_conversation"


def side_session_id(session_id: str) -> str:
    return f"{session_id}{_SUFFIX}"


def is_side_session(session_id: str) -> bool:
    return len(session_id) > len(_SUFFIX) and session_id.endswith(_SUFFIX)


def main_session_id(session_id: str) -> str:
    """The session whose side conversation this is; empty for any other session."""
    return session_id.removesuffix(_SUFFIX) if is_side_session(session_id) else ""


__all__ = ["MAIN_CONVERSATION_SOURCE", "is_side_session", "main_session_id", "side_session_id"]
