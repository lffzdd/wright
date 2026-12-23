"""Finding paths by pattern in a large folder tree.

``Path.glob`` gives nothing back while it goes through folders without a match,
so it can be neither cancelled nor timed there, and it cannot leave out hidden
folders before it has read them. The patterns mean the same here, except that a
last ``**`` names everything below a folder and a last ``/`` asks for folders
only, on every Python version.
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Callable, Iterator

# Entries of one folder between two looks at the clock and the cancellation.
_CHECK_ENTRIES = 256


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
    parts, folders_only = _parts(pattern), pattern.endswith("/")
    last = len(parts) - 1
    # Folders to visit, each with the parts of the pattern that its entries may match.
    waiting: list[tuple[str, set[int]]] = [(root, {0})]
    while waiting:
        check()
        folder, positions = waiting.pop()
        for position in sorted(positions):
            while parts[position] is None:  # ``**`` also stands for no folder at all
                position += 1
                positions.add(position)
        below: dict[str, set[int]] = {}
        found: list[str] = []
        for position in positions:
            name = parts[position]
            if not isinstance(name, str) or (name.startswith(".") and not include_hidden):
                continue
            # Asked of the file system, which decides whether case matters.
            path = os.path.join(folder, name)
            if position < last:
                if os.path.isdir(path):
                    below.setdefault(name, set()).add(position + 1)
            elif os.path.isdir(path) if folders_only else os.path.lexists(path):
                found.append(name)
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
                                if position == last:
                                    if not folders_only or _is_folder(entry, follow=True):
                                        found.append(name)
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
