"""Text formatting for the fullscreen transcript.

These functions turn session and tool values into Rich renderables. They do
not own widgets or the application event loop.
"""

from __future__ import annotations

import json
from typing import Any

from rich.console import Group
from rich.markdown import Markdown as RichMarkdown
from rich.text import Text

from ...domain.model.session.user_command import is_user_command_id
from ..i18n import t, tool_error_text
from ..rendering.diff import diff_text
from ..rendering.tool import (
    ICONS,
    call_subject,
    fields,
    outcome,
    result_outcome,
    shorten,
    shown_call,
)
from .view_models import ToolView

_COMMAND_OUTPUT_LINES = 24
_DETAIL_LINES = 200
_OWN_OUTPUT_LINES = 500
_SUBJECT_WIDTH = 60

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
    compact = f"{ring}  {ratio:.0%}"
    detail = (
        f"Context window:\n{ratio:.0%} full\n"
        f"{tokens:,} / {limit:,} tokens used\n\n"
        "Current session context"
    )
    return compact, detail, "warning" if ratio >= 0.75 else "normal"

def _short_tokens(tokens: int) -> str:
    return f"{tokens / 1_000:.1f}k" if tokens >= 1_000 else str(tokens)

def duration_text(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m {rest:02d}s" if minutes else f"{rest}s"

def usage_line(tokens: int, seconds: float | None = None) -> str:
    """What stands at the end of a turn."""
    used = t("tui.usage", tokens=_short_tokens(tokens))
    return used if seconds is None else f"{duration_text(seconds)}  ·  {used}"

def _task_usage_detail(prompt: int, completion: int, total: int) -> str:
    return (
        "Task usage:\n"
        f"{prompt:,} in\n"
        f"{completion:,} out\n"
        f"{total:,} total"
    )

def _format_assistant_text(text: str, *, draft: bool) -> Any:
    if not text:
        return "…" if draft else ""
    if draft:
        return text
    try:
        return RichMarkdown(text)
    except Exception:
        return text

def _tool_class(tool: ToolView) -> str:
    if tool.status == "error":
        return "error"
    if tool.status == "done":
        return "done"
    if tool.status == "awaiting_approval":
        return "awaiting"
    return "running"

def tool_call_line(tool: ToolView) -> str:
    name, arguments = shown_call(tool.name, tool.arguments)
    return " · ".join(part for part in (name, call_subject(name, arguments, _SUBJECT_WIDTH)) if part)

def _tool_title(tool: ToolView) -> str:
    name, _arguments = shown_call(tool.name, tool.arguments)
    summary = outcome(name, tool.result, tool.display).summary if tool.status == "done" else ""
    return f"{ICONS.get(tool.status, '○')} " + " · ".join(part for part in (tool_call_line(tool), summary) if part)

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


def _tool_body(tool: ToolView) -> Any:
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
    output = Text(tool.output) if tool.output and patch is None else result.detail
    if output.plain.strip():
        limit = _OWN_OUTPUT_LINES if is_user_command_id(tool.key) else _COMMAND_OUTPUT_LINES if name == "shell" else _DETAIL_LINES
        parts.append(shorten(output, limit, from_end=result.from_end or bool(tool.output)))
    elif result.summary:
        parts.append(Text(result.summary, style="dim"))
    if failed and tool.error:
        parts.append(Text(
            tool_error_text(tool.failure or {}, fallback=t("tool.error_line", error=tool.error)),
            style="bold red",
        ))

    if not parts:
        return Text(t("tool.no_payload"), style="dim italic")
    if len(parts) == 1:
        return parts[0]
    return Group(*parts)
