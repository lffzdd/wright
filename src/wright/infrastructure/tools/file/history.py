"""What the model knows of a file from the calls that a saved session keeps."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from ....core.text_lines import with_line_ends_of
from ....domain.model.session import ToolExecutionRecord

_LINE_NUMBER = re.compile(r"^\d+\|", re.MULTILINE)


def _edited(content: str, arguments: dict[str, Any]) -> str | None:
    for item in arguments.get("edits") or [arguments]:
        old, new = (with_line_ends_of(content, str(item.get(key) or "")) for key in ("old_text", "new_text"))
        if not old or old not in content:
            return None
        content = content.replace(old, new, -1 if item.get("replace_all") else 1)
    return content


def seen_content(records: Iterable[ToolExecutionRecord]) -> tuple[str, tuple[str, ...]] | None:
    """The whole file as the model last knew it, and the reads that showed it.

    ``records`` are the successful calls on one file, oldest first. ``None`` when
    they do not add up to all of the file.
    """
    whole: str | None = None
    calls: tuple[str, ...] = ()
    # A read from the first line on that has not reached the end, and where it goes on.
    part, part_calls, goes_on = "", (), None
    for record in records:
        name, arguments, data = record.call.name, record.call.arguments, record.result.data
        if name == "write":
            whole, calls, goes_on = with_line_ends_of(whole or "", str(arguments.get("content") or "")), (), None
        elif name == "edit":
            whole, goes_on = _edited(whole, arguments) if whole is not None else None, None
        elif name == "read" and isinstance(data, dict) and not data.get("unchanged"):
            begins = data.get("start_line"), data.get("start_column")
            if begins == (1, 1):
                part, part_calls = "", ()
            elif goes_on is None or begins != goes_on:
                continue
            part += _LINE_NUMBER.sub("", str(data.get("content") or ""))
            part_calls += (record.call.id,)
            goes_on = (data.get("next_start_line"), data.get("next_start_column")) if data.get("truncated") else None
            if goes_on is None and arguments.get("end_line") is None:
                whole, calls = part, part_calls
    return None if whole is None else (whole, calls)


__all__ = ["seen_content"]
