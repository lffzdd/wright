"""Finding paths by pattern in a large folder tree.

``Path.glob`` gives nothing back while it goes through folders without a match,
so it can be neither cancelled nor timed there, and it cannot leave out hidden
folders before it has read them. The patterns mean the same here, except that a
last ``**`` names everything below a folder and a last ``/`` asks for folders
only, on every Python version. ``{ts,tsx}`` stands for either, as in ripgrep.
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Callable, Iterator

# Entries of one folder between two looks at the clock and the cancellation.
_CHECK_ENTRIES = 256
# Patterns that braces may stand for.
_MOST_PATTERNS = 100


def _braces(pattern: str) -> tuple[int, int, list[str]] | None:
    """Where the first ``{a,b}`` starts and ends, and its choices. Without a comma, braces are plain text."""
    index = 0
    while index < len(pattern):
        if pattern[index] == "[":
            index = _after_set(pattern, index)
            continue
        if pattern[index] == "{":
            depth, start, choices, position = 0, index + 1, [], index
            while position < len(pattern):
                char = pattern[position]
                if char == "[":
                    position = _after_set(pattern, position)
                    continue
                if char == "{":
                    depth += 1
                elif char == "," and depth == 1:
                    choices.append(pattern[start:position])
                    start = position + 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        if choices:
                            return index, position + 1, [*choices, pattern[start:position]]
                        break
                position += 1
        index += 1
    return None


def _after_set(pattern: str, index: int) -> int:
    """The position after a set such as ``[!{,]``, or after the bracket if it opens none."""
    first = index + 1 + (pattern[index + 1:index + 2] == "!")
    end = pattern.find("]", first + 1)
    return end + 1 if end >= 0 else index + 1


def _expand(pattern: str) -> list[str]:
    """The patterns that ``pattern`` stands for, each once."""
    done: dict[str, None] = {}
    waiting = [pattern]
    while waiting:
        current = waiting.pop()
        found = _braces(current)
        if found is None:
            done[current] = None
        else:
            start, end, choices = found
            waiting.extend(current[:start] + choice + current[end:] for choice in reversed(choices))
        if len(done) + len(waiting) > _MOST_PATTERNS:
            raise ValueError(f"The braces in the pattern stand for more than {_MOST_PATTERNS} patterns: {pattern!r}")
    return list(done)


def _parts(pattern: str) -> list[re.Pattern | str | None]:
    """Each part as an expression for names, a plain name, or None for ``**``."""
    names = (pattern.replace("\\", "/") if os.name == "nt" else pattern).split("/")
    names = [name for name in names if name not in {"", "."}]
    if not names or ".." in names or pattern.startswith("/"):
        raise ValueError(f"Unacceptable pattern: {pattern!r}")
    if names[-1] == "**":
        names.append("*")
    flags = re.IGNORECASE if os.name == "nt" else 0
    return [
        None if name == "**" else re.compile(fnmatch.translate(name), flags) if any(char in name for char in "*?[") else name
        for name in names
    ]


def _is_folder(entry: os.DirEntry, *, follow: bool) -> bool:
    try:
        if not entry.is_dir(follow_symlinks=follow):
            return False
        # A junction on Windows is a folder that can lead back up, like a link.
        junction = getattr(entry, "is_junction", None)
        return follow or junction is None or not junction()
    except OSError:
        return False


def find_paths(
    root: str,
    pattern: str,
    *,
    include_hidden: bool = True,
    check: Callable[[], None] = lambda: None,
    unreadable: Callable[[], None] = lambda: None,
) -> Iterator[str]:
    """Paths below ``root``, each once. ``**`` does not follow links to folders.

    ``check`` is called throughout and may raise to end the search, ``unreadable``
    for every folder that cannot be listed. For ``root`` itself that is an error.
    """
    # The parts of all patterns in a row, so that one walk through the tree serves them all.
    parts: list[re.Pattern | str | None] = []
    starts: set[int] = set()
    lasts: dict[int, bool] = {}  # the last part of each pattern, and whether it asks for folders only
    for one in _expand(pattern):
        starts.add(len(parts))
        parts.extend(_parts(one))
        lasts[len(parts) - 1] = one.endswith("/")
    # Folders to visit, each with the parts of the pattern that its entries may match.
    waiting: list[tuple[str, set[int]]] = [(root, starts)]
    while waiting:
        check()
        folder, positions = waiting.pop()
        for position in sorted(positions):
            while parts[position] is None:  # ``**`` also stands for no folder at all
                position += 1
                positions.add(position)
        below: dict[str, set[int]] = {}
        found: set[str] = set()
        for position in positions:
            name = parts[position]
            if not isinstance(name, str) or (name.startswith(".") and not include_hidden):
                continue
            # Asked of the file system, which decides whether case matters.
            path = os.path.join(folder, name)
            if position not in lasts:
                if os.path.isdir(path):
                    below.setdefault(name, set()).add(position + 1)
            elif os.path.isdir(path) if lasts[position] else os.path.lexists(path):
                found.add(name)
        patterns = [position for position in positions if not isinstance(parts[position], str)]
        if patterns:
            try:
                with os.scandir(folder) as entries:
                    for number, entry in enumerate(entries):
                        if number % _CHECK_ENTRIES == _CHECK_ENTRIES - 1:
                            check()
                        name = entry.name
                        if name.startswith(".") and not include_hidden:
                            continue
                        for position in patterns:
                            expression = parts[position]
                            if expression is None:
                                if _is_folder(entry, follow=False):
                                    below.setdefault(name, set()).add(position)
                            elif expression.match(name):
                                if position in lasts:
                                    if not lasts[position] or _is_folder(entry, follow=True):
                                        found.add(name)
                                elif _is_folder(entry, follow=True):
                                    below.setdefault(name, set()).add(position + 1)
            except (FileNotFoundError, NotADirectoryError):
                if folder == root:
                    raise
            except OSError:
                if folder == root:
                    raise
                unreadable()
        for name in sorted(found):
            yield os.path.join(folder, name)
        waiting.extend((os.path.join(folder, name), below[name]) for name in sorted(below, reverse=True))
