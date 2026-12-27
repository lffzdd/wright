"""``/copy`` and ``/export``: take answers or the whole conversation out of a terminal."""

from __future__ import annotations

import base64
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..application.composition.terminal_input import copy_text
from ..application.session.controls import ControlAction
from ..application.workspace.references import shown_words
from .i18n import t


def take_out(service: Any, session: Any, action: ControlAction, send_to_terminal: Callable[[str], None]) -> str:
    """Do ``/copy`` or ``/export`` and say what came of it."""
    history = service.history()
    if action.name == "export":
        text = conversation_markdown(session.display_title(), history)
        if not text:
            return t("take_out.empty")
        return t("take_out.exported", path=_save(text, action.argument, session))
    if action.argument.lower() == "all":
        text = conversation_markdown(session.display_title(), history)
    elif not action.argument or (action.argument.isdigit() and int(action.argument) > 0):
        answers = [str(item["assistant"]) for item in history if item.get("assistant") and item.get("status") != "failed"]
        number = int(action.argument or 1)
        if answers and number > len(answers):
            return t("take_out.fewer", count=len(answers))
        text = answers[-number] if answers else ""
    else:
        return t("take_out.copy_usage")
    if not text:
        return t("take_out.empty")
    if copy_text(text):
        return t("take_out.copied", count=len(text))
    send_to_terminal(text)
    return t("take_out.sent", count=len(text))


def terminal_clipboard(text: str) -> None:
    """Ask the terminal, which may be on another computer, to put ``text`` on its clipboard."""
    # Not ``sys.stdout``: the input line replaces that and would show the escape codes.
    if sys.__stdout__ is not None:
        sys.__stdout__.write(f"\x1b]52;c;{base64.b64encode(text.encode()).decode()}\a")
        sys.__stdout__.flush()


def conversation_markdown(title: str, history: list[dict[str, Any]]) -> str:
    """The messages without tool calls, as the web console exports them. Empty when there are none."""
    blocks: list[str] = []
    shown = ""
    for item in history:
        turn, said = str(item.get("turn_id") or ""), shown_words(str(item.get("user") or ""), item.get("quotes") or ()).strip()
        names = [str(file.get("filename") or "") for file in item.get("attachments") or ()]
        said = "\n\n".join(filter(None, (said, ", ".join(filter(None, names)))))
        if item.get("run_id") and said and turn != shown:
            blocks += [f"## {t('take_out.you')}", said]
            shown = turn
        if answer := str(item.get("assistant") or "").strip():
            blocks += ["## Wright", answer]
    return "\n\n".join([f"# {' '.join(title.split()) or 'Wright'}", *blocks]) + "\n" if blocks else ""


def _save(text: str, wanted: str, session: Any) -> Path:
    folder = Path(session.workspace_dir)
    path = folder / Path(wanted.strip("\"'")).expanduser() if wanted else folder
    if path.is_dir():
        path = _free(path / _file_name(session.display_title()))
    elif not path.suffix:
        path = path.with_suffix(".md")
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(text)
    except FileExistsError:
        raise ValueError(t("take_out.exists", path=path)) from None
    except FileNotFoundError:
        raise ValueError(t("take_out.no_folder", path=path.parent)) from None
    return path


def _file_name(title: str) -> str:
    """A title as a file name that every system accepts."""
    name = " ".join(re.sub(r'[\x00-\x1f\\/:*?"<>|]+', " ", title).split())[:60].strip(" .")
    return f"{name or 'conversation'}.md"


def _free(path: Path) -> Path:
    number = 2
    found = path
    while found.exists():
        found = path.with_stem(f"{path.stem} {number}")
        number += 1
    return found


__all__ = ["conversation_markdown", "take_out", "terminal_clipboard"]
