"""A unified diff in terminal colors."""

from __future__ import annotations

from rich.text import Text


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


__all__ = ["diff_text"]
