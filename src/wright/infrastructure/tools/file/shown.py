"""What ``cat`` showed of files: one that was shown whole need not be read again before it is written.

The command has no authority to read files here. So only its words and its
output are kept, and the tool that asks compares them with the file it may read.
"""

from __future__ import annotations

import os
import shlex

from ....domain.model.tool_runtime import ToolRuntime

_KEY = "shown_by_commands"
_SHOWS = "cat"
_MOST_FILES = 30
_MOST_CHARS = 200_000


def remember_shown_files(command: str, output: str, runtime: ToolRuntime) -> list[str]:
    """The files that a ``cat`` in ``command`` names. A folder it changes to first is not followed."""
    if runtime.execution is None or len(output) > _MOST_CHARS:
        return []
    try:
        words = shlex.split(command)
    except ValueError:
        return []
    if _SHOWS not in words or "cd" in words:
        return []
    folder = runtime.execution.cwd().value
    named = [word.rstrip(";") for word in words[words.index(_SHOWS) + 1:] if not word.startswith("-")]
    paths = [os.path.realpath(os.path.join(folder, name)) for name in dict.fromkeys(named) if name]
    with runtime.scratch_lock:
        shown = runtime.scratch.setdefault(_KEY, {})
        for path in paths[:_MOST_FILES]:
            shown.pop(path, None)
            shown[path] = (output, runtime.tool_call_id)
        while len(shown) > _MOST_FILES:
            del shown[next(iter(shown))]
    return paths


def shown_by_command(path: str, runtime: ToolRuntime) -> tuple[str, str] | None:
    """The output that may show this file, and the call it came from."""
    return runtime.scratch.get(_KEY, {}).get(path)


__all__ = ["remember_shown_files", "shown_by_command"]
