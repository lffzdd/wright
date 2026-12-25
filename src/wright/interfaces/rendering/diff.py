"""A unified diff in terminal colors."""

from __future__ import annotations

import re
from typing import Any

from rich.text import Text

from ..i18n import t


def diff_text(patch: str) -> Text:
    styled = Text()
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            style = "green"
        elif line.startswith("-") and not line.startswith("---"):
            style = "red"
        else:
            style = "cyan" if line.startswith("@@") else "dim"
        styled.append(line + "\n", style=style)
    return styled


def without_file_names(patch: str) -> str:
    """The changed lines alone, for a place that has named the file already."""
    if len(re.findall(r"^--- ", patch, re.MULTILINE)) == 1:
        return re.sub(r"\A--- .*\n\+\+\+ .*\n", "", patch)
    return patch


def caused_errors_text(data: Any) -> str:
    """The errors an edit caused, as its result lists them."""
    errors = data.get("new_errors") if isinstance(data, dict) else None
    if not isinstance(errors, list) or not errors:
        return ""
    lines = [t("tool.new_errors"), *(f"  {error}" for error in errors)]
    if more := data.get("more_new_errors"):
        lines.append("  " + t("tool.more_errors", count=more))
    return "\n".join(lines)


__all__ = ["caused_errors_text", "diff_text", "without_file_names"]
