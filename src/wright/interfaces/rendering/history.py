"""Format the shared history projection for a terminal.

Which messages are real user input is decided in
``application.session.history_projection``. This module only truncates and
labels attachments.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...application.session.history_projection import project_history, seed_ids
from ...application.workspace.references import shown_words
from ..i18n import t


@dataclass(frozen=True)
class AttachmentLabel:
    filename: str
    width: int
    height: int


def _items(
    session_state: Any, *, max_turns: int | None, items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if items is None and hasattr(session_state, "history_items"):
        items = session_state.history_items()
    if items is None:
        items = project_history(session_state, *seed_ids(session_state))
    if max_turns is None:
        return items
    return items[-max_turns:]


def collect_history_pairs(
    session_state: Any,
    *,
    max_turns: int | None = 5,
) -> list[tuple[str, str]]:
    """User/assistant pairs from the shared projection, in turn order."""

    pairs: list[tuple[str, str]] = []
    for item in _items(session_state, max_turns=max_turns):
        user_text = shown_words(str(item.get("user") or ""), item.get("quotes") or ())
        answer = str(item.get("assistant") or "")
        if user_text or answer:
            pairs.append((user_text, answer))
    return pairs


def collect_history_entries(
    session_state: Any,
    *,
    max_turns: int | None = 5,
    items: list[dict[str, Any]] | None = None,
) -> list[tuple[str, str, tuple[AttachmentLabel, ...]]]:
    """History pairs plus safe attachment labels. No storage paths. ``items`` is a projection already made."""

    entries: list[tuple[str, str, tuple[AttachmentLabel, ...]]] = []
    for item in _items(session_state, max_turns=max_turns, items=items):
        labels = tuple(
            AttachmentLabel(
                filename=str(attachment.get("filename") or "image"),
                width=int(attachment.get("width") or 0),
                height=int(attachment.get("height") or 0),
            )
            for attachment in item.get("attachments") or []
            if isinstance(attachment, dict)
        )
        user_text = "\n\n".join(filter(None, (shown_words(str(item.get("user") or ""), item.get("quotes") or ()), *map(shown_words, item.get("added", [])))))
        answer = str(item.get("assistant") or "")
        if item.get("status") == "cancelled":
            answer = "\n\n".join(filter(None, (answer, t("turn.stopped"))))
        # A run without any reply is listed under its own id, and its text already is the reason.
        if answer and item.get("status") == "interrupted" and item.get("turn_id") != item.get("run_id"):
            answer = f"{answer}\n\n{t('history.interrupted')}"
        if user_text or answer or labels:
            entries.append((user_text, answer, labels))
    return entries


def shortened(answer: str, limit: int = 300) -> str:
    """The start of a long answer, cut where its Markdown still reads right."""
    if len(answer) <= limit:
        return answer
    start = answer[:limit]
    whole_lines = start.rpartition("\n")[0].rstrip()
    if not whole_lines:
        # One long line: cut before a mark that would stay open.
        for mark in ("**", "`"):
            if start.count(mark) % 2:
                start = start.rpartition(mark)[0]
        return start.rstrip() + "…"
    fences = [line.strip() for line in whole_lines.split("\n") if line.lstrip().startswith("```")]
    return f"{whole_lines}\n```" if len(fences) % 2 else whole_lines


def show_joined_history(renderer: Any, service: Any, text: str) -> bool:
    """Answer /history here for a session that runs elsewhere, so that only this window shows it."""
    words = text.split()
    session = getattr(getattr(service, "runtime", None), "session_state", None)
    if words[:1] != ["/history"] or not hasattr(session, "history_items"):
        return False
    render = getattr(renderer, "render_session_history", None)
    argument = words[1].lower() if len(words) > 1 else ""
    if argument not in {"", "all"} and not argument.isdigit():
        renderer.on_system_notice(t("notice.history_usage"))
    elif not callable(render):
        renderer.on_system_notice(t("history.above"))
    else:
        render(session, pager=True) if argument == "all" else render(session, max_turns=int(argument or 5))
    return True
