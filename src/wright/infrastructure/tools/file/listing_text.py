"""Found places as the text a model reads.

As objects, every match repeats its path and four field names. A search then
takes two to four times the tokens and pushes files that were read out of a
small context window.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def with_places_as_text(data: dict[str, Any]) -> dict[str, Any]:
    """``data`` with its matches grouped by file, as :func:`lines_by_file` writes them."""
    if not data.get("matches"):
        return data
    return {**data, "matches": lines_by_file((item["path"], item["line"], item["text"], True) for item in data["matches"])}


def with_paths_as_text(data: dict[str, Any], key: str) -> dict[str, Any]:
    """``data`` with the entries under ``key`` as one path per line; a folder ends with a slash."""
    return {**data, key: _paths(data[key])} if data.get(key) else data


def lines_by_file(places: Iterable[tuple[str, int, str, bool]]) -> str:
    """As ripgrep prints them: the path once, then ``line:text`` for each match and ``line-text`` for a line near one.

    Nothing stands before the text: models copy it into an edit, where one more space no longer matches the file.
    """
    lines: list[str] = []
    path: str | None = None
    last: tuple[int, str] | None = None
    for name, line, text, is_match in places:
        if name != path:
            path, last = name, None
            lines.append(name)
        # Two hits in one line differ only in the column, unless they are far apart in a long one.
        if (line, text) != last:
            lines.append(f"{line}{':' if is_match else '-'}{text}")
        last = (line, text)
    return "\n".join(lines)


def files_with_counts(files: Iterable[dict[str, Any]]) -> str:
    """One file per line with its number of matching lines."""
    return "\n".join(f"{item['path']}: {item['count']}" for item in files)


def _paths(entries: Iterable[dict[str, Any]]) -> str:
    return "\n".join(_path(entry) for entry in entries)


def _path(entry: dict[str, Any]) -> str:
    kind, size = entry.get("type"), entry.get("size")
    if entry.get("leads_to"):
        return f"{entry['path']}{'/' if kind == 'directory' else ''} -> {entry['leads_to']}"
    if kind == "directory":
        return f"{entry['path']}/"
    if kind not in {"file", None}:
        return f"{entry['path']} ({kind})"
    return f"{entry['path']} ({size:,} bytes)" if size is not None else str(entry["path"])


__all__ = ["files_with_counts", "lines_by_file", "with_paths_as_text", "with_places_as_text"]
