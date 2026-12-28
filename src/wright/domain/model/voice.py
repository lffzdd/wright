"""The words spoken input is likely to hold, and writing them the way code does."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePath

# Words of the trade that speech recognition gets wrong without a hint, as Claude Code hints them.
CODE_WORDS = (
    "MCP", "symlink", "grep", "regex", "localhost", "codebase", "TypeScript", "JavaScript", "JSON", "OAuth", "webhook",
    "gRPC", "dotfiles", "subagent", "worktree", "pytest", "GitHub", "npm", "async", "middleware",
)
MAX_WORDS = 50
# A longer recording is refused by some providers, and is no message any more.
MAX_SECONDS = 300
_SPOKEN = re.compile(r"[A-Za-z0-9]+(?:[ \-_]+[A-Za-z0-9]+)*")


def _parts(name: str) -> list[str]:
    return [part for part in re.split(r"[-_./\s]+", name) if 2 < len(part) <= 20]


def vocabulary(project: str = "", branch: str = "", files: Iterable[str] = ()) -> tuple[str, ...]:
    """Hints for a recording: the project and branch, common code words, then files that were changed."""
    words = [project] if 2 < len(project) <= 50 else []
    words += _parts(branch) if branch != "HEAD" else []
    words += CODE_WORDS
    for path in files:
        words += _parts(PurePath(path).stem)
    unique: dict[str, str] = {}
    for word in words:
        unique.setdefault(word.lower(), word)
    return tuple(unique.values())[:MAX_WORDS]


def respell(text: str, words: Iterable[str]) -> str:
    """``work tree`` and ``type script`` as the vocabulary writes them.

    Nothing is guessed: the letters have to be the same.
    """
    known = {re.sub(r"[^a-z0-9]", "", word.lower()): word for word in words}
    longest = max((len(key) for key in known), default=0)

    def phrase(match: re.Match[str]) -> str:
        pieces = re.split(r"([ \-_]+)", match.group())
        out: list[str] = []
        start = 0
        while start < len(pieces):
            joined, taken = "", 0
            for end in range(start, len(pieces), 2):
                joined += pieces[end].lower()
                if len(joined) > longest:
                    break
                # A single word gains capitals such as those of JSON, and never loses its own.
                if joined in known and (end > start or not known[joined].islower()):
                    taken = end - start + 1
                    found = known[joined]
            if taken:
                out.append(found)
                start += taken
            else:
                out.append(pieces[start])
                start += 1
            if start < len(pieces):
                out.append(pieces[start])
                start += 1
        return "".join(out)

    return _SPOKEN.sub(phrase, text)


__all__ = ["CODE_WORDS", "MAX_SECONDS", "MAX_WORDS", "respell", "vocabulary"]
