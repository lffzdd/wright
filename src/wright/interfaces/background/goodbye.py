"""The end of a terminal interface: what it leaves running, and what it says about that."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..i18n import t
from .home import TerminalHome
from .resident import keep_schedules
from .stay import stay


def left_text(session_ids: list[str]) -> str:
    """How to get back to sessions that go on without a window."""
    return "\n".join(t("background.left", session_id=session_id) for session_id in session_ids)


def end_interface(
    directory: Any, project_root: Path, home: TerminalHome, *, leave: bool, keep: bool, goodbye: Callable[[], str],
) -> None:
    """Close the sessions, or with ``leave`` or a lost terminal finish their work first, apart from the terminal."""
    home.unwound()
    if home.lost or leave:
        if not home.lost:
            print(left_text([item["session_id"] for item in directory.working_sessions()]))
        home.leave()
        try:
            stay(directory, project_root)
        finally:
            directory.shutdown()
        if keep and directory.has_schedules():
            keep_schedules(project_root)
        return
    text = goodbye()
    directory.shutdown()
    if text:
        print(text)
    if keep and directory.has_schedules() and keep_schedules(project_root):
        print(t("background.schedules"))


__all__ = ["end_interface", "left_text"]
