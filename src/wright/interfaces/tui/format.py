"""Text formatting for the fullscreen transcript.

These functions turn session and tool values into Rich renderables. They do
not own widgets or the application event loop.
"""

from __future__ import annotations

import json
from typing import Any

from rich.cells import cell_len
from rich.console import Group
from rich.text import Text
from textual.content import Content

from ...domain.model.session.user_command import is_user_command_id
from ..i18n import t
from ..rendering.answer_markdown import AnswerMarkdown
from ..rendering.diff import diff_text
from ..rendering.tool import (
    call_failure,
    call_name,
    call_subject,
    fields,
    outcome,
    output_size,
    printed_text,
    result_outcome,
    result_subject,
    shorten,
    shown_call,
)
from .styles import DIM, GRAY, GREEN, RED, SOFT, VIOLET, YELLOW
from .view_models import ToolView

_COMMAND_OUTPUT_LINES = 24
_DETAIL_LINES = 200
_OWN_OUTPUT_LINES = 500
_WHOLE_LINES = 20_000
_SUBJECT_WIDTH = 60
_KEY_GAP = "  │  "
_MARK = "◆"
_MARK_COLORS = {"done": GRAY, "running": VIOLET, "awaiting": YELLOW, "error": RED}
_VERBS = frozenset((
    "shell", "read", "edit", "write", "ls", "glob", "grep", "web_fetch", "web_search", "ask_user",
    "shell_output", "shell_kill", "read_result",
))

def _json_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except Exception:
        return str(value)

def _context_ring(tokens: int | None, limit: int | None) -> tuple[str, str, str]:
    """Format the current session context for a compact indicator and tooltip."""
    if tokens is None or not limit:
        return "○", t("tui.context.waiting"), t("tui.context.waiting_detail")
    ratio = max(0.0, min(tokens / limit, 1.0))
    ring = ("○", "◔", "◑", "◕", "●")[min(4, int(ratio * 4.999))]
    compact = f"{ring} {tokens_short(tokens)} / {tokens_short(limit)}"
    detail = t("tui.context.detail", share=f"{ratio:.0%}", used=f"{tokens:,}", limit=f"{limit:,}")
    return compact, detail, "warning" if ratio >= 0.75 else "normal"

def task_usage_detail(prompt: int, completion: int, total: int) -> str:
    return t("tui.usage.detail", input=f"{prompt:,}", output=f"{completion:,}", total=f"{total:,}")

def _format_assistant_text(text: str, *, draft: bool) -> Any:
    if not text:
        return "…" if draft else ""
    if draft:
        return text
    try:
        return AnswerMarkdown(text)
    except Exception:
        return text

def fitting_keys(text: str, width: int) -> str:
    """A line of keys without those that have no room. The last one leads to all of them, so it stays."""
    *keys, last = text.split(_KEY_GAP)
    while keys and cell_len(_KEY_GAP.join([*keys, last])) > width:
        keys.pop()
    return _KEY_GAP.join([*keys, last])


def key_line(text: str) -> Content:
    """``Enter:send  │  …`` with the keys in bold."""
    parts: list[Any] = []
    for number, item in enumerate(text.split(_KEY_GAP)):
        key, colon, does = (item, "", "") if item.startswith("●") else item.partition(":")
        parts += [(_KEY_GAP, DIM)] if number else []
        parts += [(key, f"bold {SOFT}"), (colon + does, GRAY)]
    return Content.assemble(*parts)


def row_title(state: str, verb: str, rest: str) -> Content:
    """One line of work: a mark in the color of its state, what is done, and to what."""
    mark = "✗" if state == "error" else _MARK  # not by color alone
    return Content.assemble((f"{mark} ", _MARK_COLORS.get(state, GRAY)), (verb, "bold"), f" {rest}" if rest else "")


def tokens_short(count: int) -> str:
    if count < 1_000:
        return str(count)
    if count < 1_000_000:
        return f"{count / 1_000:.1f}K" if count < 10_000 else f"{count // 1_000}K"
    return f"{count / 1_000_000:.1f}M"


def _tool_class(tool: ToolView) -> str:
    if tool.status == "error":
        return "error"
    if tool.status == "done":
        return "done"
    if tool.status == "awaiting_approval":
        return "awaiting"
    return "running"

def _call_parts(tool: ToolView) -> tuple[str, str]:
    """What a call does, as a verb, and to what."""
    name, arguments = shown_call(tool.name, tool.arguments)
    subject = result_subject(name, tool.result, tool.display, _SUBJECT_WIDTH) or call_subject(name, arguments, _SUBJECT_WIDTH)
    if name == "shell":
        subject = subject.removeprefix("$ ")
    return verb_of(name), subject


def tool_call_line(tool: ToolView) -> str:
    return " ".join(part for part in _call_parts(tool) if part)


def _tool_title(tool: ToolView) -> Content:
    name, _arguments = shown_call(tool.name, tool.arguments)
    if tool.status == "done":
        summary = outcome(name, tool.result, tool.display).summary or output_size(name, tool.result)
    else:
        summary = _failure_note(tool) if tool.status == "error" else ""
    verb, subject = _call_parts(tool)
    title = row_title(_tool_class(tool), verb, subject)
    if name == "shell" and tool.status == "done":  # the one kind of work that can end well or badly by itself
        title = Content.assemble((f"{_MARK} ", GREEN), title[2:])
    return title + Content.styled(f" · {summary}", RED if tool.status == "error" else GRAY) if summary else title


def call_text(tool: ToolView) -> str:
    """A call to paste elsewhere: the command or what it was about, and all of what came back."""
    name, arguments = shown_call(tool.name, tool.arguments)
    command = arguments.get("command")
    failed = tool.status == "error"
    data = (tool.failure or {}).get("data") if failed else tool.result
    found = _display_diff(tool) or tool.output or result_outcome(name, {"ok": not failed, "data": data, "display": tool.display}).detail.plain
    head = f"$ {command}" if isinstance(command, str) else tool_call_line(tool)
    return "\n".join(part for part in (head, found.rstrip("\n"), tool.error if failed else "") if part)


def in_plan_pane(tool: ToolView) -> bool:
    """Steps written to the plan show there, not as a row of the conversation. A failure still does."""
    return tool.status != "error" and shown_call(tool.name, tool.arguments)[0] == "update_plan"


def verb_of(name: str) -> str:
    return t(f"tool.verb.{name}") if name in _VERBS else call_name(name)


def _failure_note(tool: ToolView) -> str:
    """Why a call failed, for the title of its card, which cuts what has no room."""
    reason = call_failure(tool.failure or {}, tool.error or "").strip()
    return reason.splitlines()[0] if reason else ""


def _display_diff(tool: ToolView) -> str | None:
    display = tool.display
    if isinstance(display, dict) and isinstance(display.get("diff"), str):
        return display["diff"]
    return None


def _replacements(args: dict[str, Any]) -> Text:
    """What an edit is going to change, before its result shows the lines around it."""
    pairs = [item for item in args["edits"] if isinstance(item, dict)] if isinstance(args.get("edits"), list) else [args]
    rows: list[str] = []
    for item in pairs:
        old_text, new_text = str(item.get("old_text") or ""), str(item.get("new_text") or "")
        if old_text or new_text:
            rows.extend(f"-{line}" for line in old_text.splitlines() or [""])
            rows.extend(f"+{line}" for line in new_text.splitlines() or [""])
    return diff_text("\n".join(rows)) if rows else Text(t("tool.no_changes"), style="dim italic")


def _tool_body(tool: ToolView, *, whole: bool = False) -> Any:
    """What a card shows when it is open. ``whole`` leaves nothing out, for the viewer."""
    name, args = shown_call(tool.name, tool.arguments)
    patch = _display_diff(tool)
    parts: list[Any] = []
    if patch is None and args:
        if isinstance(args.get("command"), str):
            parts.append(Text(f"$ {args['command']}", style="bold cyan"))
        elif name == "edit":
            parts.append(_replacements(args))
        else:
            parts.append(fields(args))

    failed = tool.status == "error"
    data = (tool.failure or {}).get("data") if failed else tool.result
    # A failed command still says in its output what went wrong.
    result = result_outcome(name, {"ok": not failed, "data": data, "display": tool.display})
    output = printed_text(tool.output) if tool.output and patch is None else result.detail
    if output.plain.strip():
        limit = _WHOLE_LINES if whole else _OWN_OUTPUT_LINES if is_user_command_id(tool.key) else _COMMAND_OUTPUT_LINES if name == "shell" else _DETAIL_LINES
        parts.append(shorten(output, limit, from_end=result.from_end or bool(tool.output)))
    elif result.summary:
        parts.append(Text(result.summary, style="dim"))
    if failed and tool.error:
        reason = call_failure(tool.failure or {}, tool.error)
        parts.append(Text(t("tool.error_line", error=reason) if reason == tool.error else reason, style="bold red"))

    if not parts:
        return Text(t("tool.no_payload"), style="dim italic")
    if len(parts) == 1:
        return parts[0]
    return Group(*parts)
