"""Tell the user's own words from content attached to their message.

A user message can carry files the user pointed at. Their text is material to
work on; it was not said by the user, so nothing that asks "what did the user
want or forbid" may read it as such.
"""

from __future__ import annotations

import re

# Starts the part of a message that an editor attached.
ATTACHED_CONTENT_HEADER = "[attached by the editor]"
# The header lines ``references.py`` and ``documents.py`` in ``application/workspace`` write per file.
_ATTACHMENT = re.compile(
    r"(?m)^(?:"
    + re.escape(ATTACHED_CONTENT_HEADER)
    + r"$|\[file [^\n]* (?:sha256=[0-9a-f]{64} (?:captured|binary|too_large)|missing when the turn started|not read: )|\[attached file [^\n]+\]$"
    # What the agent is told about a preset or a conversation the message names, from ``mentions.py`` there.
    r"|\[(?:preset|conversation) \"[^\n]*\]$)"
)


def user_words(content: str) -> tuple[str, bool]:
    """What the user wrote, and whether attached content was left out."""
    found = _ATTACHMENT.search(content)
    return (content, False) if found is None else (content[:found.start()].rstrip(), True)


_ATTACHED_NAME = re.compile(
    r"(?m)^\[(?:attached )?file (.+?)(?: sha256=| size=\d| missing when the turn started| not read: |\]$)"
)
# A conversation is named with the beginning of its id.
_MENTION = re.compile(r"@\[([^\]\n]+?)(?: #[0-9a-f]{6,12})?\]")


def request_title(content: str) -> str:
    """A request as a title: the words without the attached text, or the files' names when there are no words."""
    words, attached = user_words(content)
    if attached and not words.strip():
        return ", ".join(dict.fromkeys(_ATTACHED_NAME.findall(content))) or content
    return _MENTION.sub(r"\1", words)


__all__ = ["ATTACHED_CONTENT_HEADER", "request_title", "user_words"]
