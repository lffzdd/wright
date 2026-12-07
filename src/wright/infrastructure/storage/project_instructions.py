"""The project's own instructions for agents, read from its AGENTS.md."""

from __future__ import annotations

from pathlib import Path

PROJECT_INSTRUCTIONS_FILE = "AGENTS.md"
# A long file is cut here, so one project cannot crowd out the rest of the context.
MAX_PROJECT_INSTRUCTIONS_CHARS = 20_000


def read_project_instructions(root: Path | None) -> str:
    """The text of ``AGENTS.md`` at the project root, or "" when there is none or it cannot be read."""
    if root is None:
        return ""
    try:
        text = (Path(root) / PROJECT_INSTRUCTIONS_FILE).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(text) > MAX_PROJECT_INSTRUCTIONS_CHARS:
        text = text[:MAX_PROJECT_INSTRUCTIONS_CHARS].rstrip() + f"\n\n[{PROJECT_INSTRUCTIONS_FILE} was cut here]"
    return text


__all__ = ["MAX_PROJECT_INSTRUCTIONS_CHARS", "PROJECT_INSTRUCTIONS_FILE", "read_project_instructions"]
