"""How a tool call and its result read in the terminal, for the fullscreen interface and the plain console.

The model gets results as data. A person gets one line that says what was done
and what came of it, and the rest as text.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from rich.text import Text

from ...domain.model.tool_names import CALL_TOOL, canonical_tool_name
from ..i18n import t, tool_error_text
from .agents import agent_facts
from .diff import caused_errors_text, diff_text, without_file_names

_PATH_ARGUMENTS = ("path", "file_path", "file", "directory")
_QUERY_ARGUMENTS = ("query", "pattern")
_TASK_ARGUMENTS = ("description", "task", "instruction", "prompt", "url", "skill_id")
_PLAN_MARKS = {"completed": "✓", "in_progress": "▸", "blocked": "!", "cancelled": "✗"}
ICONS = {"planned": "○", "awaiting_approval": "⚠", "running": "⏳", "done": "✓", "error": "✗"}


def shown_call(name: str, arguments: Any) -> tuple[str, dict[str, Any]]:
    """The tool a call runs: ``call_tool`` only wraps another one."""
    arguments = arguments if isinstance(arguments, dict) else {}
    inner = arguments.get("name")
    if name == CALL_TOOL and isinstance(inner, str) and inner.strip():
        nested = arguments.get("arguments")
        return canonical_tool_name(inner.strip()), nested if isinstance(nested, dict) else {}
    return canonical_tool_name(name), arguments


def call_name(name: str) -> str:
    """The tool in the words of a reader."""
    known = {"spawn_agent": "agent.name", "update_plan": "tool.plan_name", "report_findings": "tool.findings_name", "suggest_blocks": "tool.suggest_name", "suggest_instructions": "tool.instructions_name",
             "suggest_preset": "tool.preset_name"}
    return t(known[name]) if name in known else name


def call_line(name: str, arguments: Any, width: int = 36) -> str:
    """A call in one short phrase, such as ``read src/app.py``."""
    name, arguments = shown_call(name, arguments)
    return " ".join(part for part in (call_name(name), call_subject(name, arguments, width)) if part)


def call_subject(name: str, arguments: dict[str, Any], width: int = 36) -> str:
    """What the call is about, on one line."""

    def text(*keys: str) -> str:
        return next((" ".join(arguments[key].split()) for key in keys if isinstance(arguments.get(key), str) and arguments[key].strip()), "")

    if name == "spawn_agent":
        return shortened(text("title", "task"), width)
    if name == "shell" and text("command") and (said := text("description")):
        return shortened(said, width)
    if command := text("command"):
        return f"$ {shortened(command, width)}"
    if name == "code_lookup" and text("symbol"):
        return shortened(f"{text('action')} {text('symbol')}", width)
    if path := text(*_PATH_ARGUMENTS) if not text("pattern") else "":
        parts = re.split(r"[\\/]", path)
        absolute = path[:1] in {"/", "~"} or path[1:2] == ":"
        return path if not absolute or len(parts) <= 3 else "/".join(["…", *parts[-2:]])
    if query := text(*_QUERY_ARGUMENTS):
        return f'"{shortened(query, width)}"'
    if task := text(*_TASK_ARGUMENTS):
        return shortened(task, width)
    return next((shortened(" ".join(value.split()), width) for value in arguments.values() if isinstance(value, str) and value.strip()), "")


def result_subject(name: str, data: Any, display: Any = None, width: int = 36) -> str:
    """What the call was about, where only its result can say it: its arguments hold just an id."""
    subject = display.get("subject") if isinstance(display, dict) else ""
    if name in {"shell_output", "shell_kill"} and isinstance(data, dict) and data.get("description"):
        subject = f"$ {data['description']}"
    return shortened(" ".join(str(subject or "").split()), width)


def shortened(text: str, width: int) -> str:
    return text if len(text) <= width else f"{text[:max(1, width - 1)]}…"


@dataclass(frozen=True)
class Outcome:
    """A successful result: a few words for the title, and the text behind them."""

    summary: str = ""
    detail: Text = field(default_factory=Text)
    # The words say enough; the text is for a reader who asks for it.
    quiet: bool = False
    # What matters is at the end, as in the output of a command.
    from_end: bool = False


def result_outcome(name: str, result: Any) -> Outcome:
    """What a settled call shows besides its error. A failed command still says in its output what went wrong."""
    result = result if isinstance(result, dict) else {}
    data = result.get("data")
    if result.get("ok") or (name in {"shell", "shell_output"} and isinstance(data, dict) and "output" in data):
        return outcome(name, data, result.get("display"))
    return Outcome()


def outcome(name: str, data: Any, display: Any = None) -> Outcome:
    if isinstance(display, dict):
        if isinstance(display.get("diff"), str):
            return _change(data, display)
        if isinstance(display.get("steps"), list):
            return _plan(display["steps"])
        if isinstance(display.get("findings"), list):
            return _findings(display["findings"])
    if not isinstance(data, dict):
        return Outcome(detail=Text(plain(data)))
    if data.get("agent_task_id") and data.get("status"):
        return _agent(data)
    if name == "suggest_blocks" and isinstance(data.get("suggested"), list):
        names = [str(item) for item in data["suggested"]]
        if "added" in data:
            said = "tool.suggest_added" if data["added"] else "tool.suggest_skipped"
            return Outcome(t(said, names=" · ".join(t(f"block.{item}") for item in names)))
        command = "/blocks " + " ".join(f"+{item}" for item in names)
        return Outcome(t("tool.suggest", names=" · ".join(t(f"block.{item}") for item in names), command=command))
    if name == "suggest_instructions" and "new" in data:
        change = " → ".join(filter(None, (str(data.get("old") or ""), str(data["new"]) or "∅")))
        return Outcome(t("tool.instructions", change=change))
    if name == "suggest_preset" and "wish" in data:
        return Outcome(" ".join(filter(None, (str(data["wish"]), t("tool.preset")))))
    if name == "ask_user" and isinstance(data.get("answer"), str):
        return Outcome(shortened(" ".join(data["answer"].split()), 60), Text(data["answer"]), quiet=True)
    known = _command(data) if name in {"shell", "shell_output"} and ("output" in data or left_running(data)) else _listing(data) or _read(data)
    if known is not None:
        return known
    if isinstance(data.get("content"), str) and data["content"].strip():
        return Outcome(detail=Text(data["content"]))
    message = data.get("message")
    if isinstance(message, str) and message and "\n" not in message and len(data) == 1:
        return Outcome(summary=message)
    return Outcome(detail=fields(data))


def _change(data: Any, display: dict[str, Any]) -> Outcome:
    patch = display["diff"]
    if not patch.strip():
        return Outcome(summary=t("tool.no_changes"))
    detail = diff_text(without_file_names(patch))
    if caused := caused_errors_text(data):
        detail.append(caused, style="red")
    added, removed = display.get("additions"), display.get("deletions")
    return Outcome(f"+{added} −{removed}" if isinstance(added, int) and isinstance(removed, int) else "", detail)


def _agent(data: dict[str, Any]) -> Outcome:
    """What a delegated agent answered; its ids and counters are for the model."""
    usage = data.get("usage")
    facts = agent_facts({
        "status": data["status"], "steps": data.get("steps_used"),
        "usage": usage.get("total_tokens") if isinstance(usage, dict) else None,
    })
    return Outcome(facts, Text(str(data.get("result") or "")), quiet=True)


def _plan(steps: list[Any]) -> Outcome:
    steps = [step for step in steps if isinstance(step, dict)]
    done = sum(step.get("status") == "completed" for step in steps)
    return Outcome(t("tool.plan_done", done=done, count=len(steps)), Text("\n".join(map(_step_line, steps))))


def _findings(findings: list[Any]) -> Outcome:
    """What a review found, worst first, as the page shows it at the lines."""
    findings = [item for item in findings if isinstance(item, dict)]
    if not findings:
        return Outcome(t("tool.findings_none"))
    blocks = []
    for item in findings:
        place = f"{item.get('path')}:{item['line']}" if item.get("line") else str(item.get("path") or "")
        severity = t(f"tool.severity.{item['severity']}") if item.get("severity") in {"high", "medium", "low"} else ""
        blocks.append(f"[{severity}] {place}\n{item.get('title') or ''}\n{item.get('body') or ''}".rstrip())
    return Outcome(_count("finding", len(findings)), Text("\n\n".join(blocks)))


def _step_line(step: dict[str, Any]) -> str:
    note = f" ({step['note']})" if step.get("note") else ""
    return f"{_PLAN_MARKS.get(str(step.get('status')), '○')} {step.get('title') or ''}{note}"


def _steps(result: Any) -> list[dict[str, Any]]:
    display = result.get("display") if isinstance(result, dict) else None
    steps = display.get("steps") if isinstance(display, dict) else None
    return [step for step in steps if isinstance(step, dict)] if isinstance(steps, list) else []


def plan_titles(result: Any) -> list[str]:
    """The steps of the plan that this call wrote. Empty for any other call."""
    return [str(step.get("title") or "") for step in _steps(result)]


def running_steps(result: Any) -> list[str]:
    """The lines of the steps being worked on, for a reader who has seen the whole plan."""
    return [_step_line(step) for step in _steps(result) if step.get("status") == "in_progress"]


def left_running(data: dict[str, Any]) -> bool:
    """Whether the call returned while its command runs on. Its message then tells the agent what to do next."""
    return bool(data.get("command_id")) and "timed_out" in data and "returncode" not in data and not data.get("terminal")


def printed_text(output: str) -> Text:
    """What a command printed. Changes, such as those of ``git diff``, get their colors."""
    return diff_text(output) if re.search(r"^@@ ", output, re.MULTILINE) else Text(output)


def _command(data: dict[str, Any]) -> Outcome:
    if left_running(data):
        printed = str(data.get("output") or data.get("output_so_far") or "").rstrip("\n")
        return Outcome(detail=Text("\n".join(filter(None, (printed, t("tool.in_background"))))), from_end=True)
    parts = [str(data[key]).rstrip("\n") for key in ("output", "message") if data.get(key)]
    output = "\n".join(parts)
    return Outcome(detail=printed_text(output), from_end=True)


def call_failure(failure: dict[str, Any], fallback: str) -> str:
    """Why a call failed, in the interface language where Wright knows the reason."""
    data = failure.get("data")
    code = data.get("returncode") if isinstance(data, dict) else None
    if fallback.strip() == f"Command exited with code {code}":
        return t("tool.exit_code", code=code)
    return tool_error_text(failure, fallback=fallback)


def output_size(name: str, data: Any) -> str:
    """How much a command printed, for a place that does not show the output itself."""
    if name != "shell" or not isinstance(data, dict) or "returncode" not in data:
        return ""
    lines = len(str(data.get("output") or "").splitlines())
    if not lines:
        return t("tool.no_output")
    return t("tool.output_cut") if data.get("truncated") else _count("line", lines)


def _listing(data: dict[str, Any]) -> Outcome | None:
    """Searches and folders: how much was found, and the places."""
    note = [str(data["note"])] if data.get("note") else []
    more = "+" if data.get("truncated") or data.get("incomplete") else ""
    for key, noun in (("matches", "match"), ("entries", "entry"), ("results", "result"), ("symbols", "symbol")):
        items = data.get(key)
        if not isinstance(items, list):
            continue
        lines = [_item(item) for item in items]
        if key == "matches" and items and not any(isinstance(item, dict) and item.get("line") for item in items):
            noun = "path"
        return Outcome(_count(noun, len(items), more), Text("\n".join([*lines, *note])), quiet=True)
    return None


def _item(item: Any) -> str:
    if not isinstance(item, dict):
        return plain(item)
    if item.get("path"):
        place = f"{item['path']}:{item['line']}" if item.get("line") else str(item["path"])
        said = str(item.get("text") or item.get("count") or "").strip()
        return f"{place}: {said}" if said else place
    if item.get("title") or item.get("url"):
        return "  ".join(str(item[key]) for key in ("title", "url") if item.get(key))
    if item.get("name"):
        return f"{item['name']}/" if item.get("type") == "directory" else str(item["name"])
    return plain(item)


def _read(data: dict[str, Any]) -> Outcome | None:
    """Files, pages and pictures: how much was read, and the text."""
    if data.get("type") == "image":
        return Outcome(f"{data.get('width')}×{data.get('height')}", quiet=True)
    if data.get("unchanged"):
        return Outcome(t("tool.unchanged"), quiet=True)
    content = data.get("content")
    if data.get("skill_id") and data.get("body"):
        return Outcome(str(data.get("name") or ""), Text(str(data.get("body") or "")), quiet=True)
    if not isinstance(content, str):
        return None
    start, end = data.get("start_line"), data.get("end_line")
    if isinstance(start, int) and isinstance(end, int):
        whole = start == 1 and not data.get("truncated")
        return Outcome(
            _count("line", max(0, end - start + 1)) if whole else t("tool.line_range", start=start, end=end), Text(content), quiet=True)
    if data.get("url") and isinstance(data.get("total_chars"), int):
        return Outcome(str(data.get("title") or _count("character", data["total_chars"])), Text(content), quiet=True)
    return None


def _count(noun: str, count: int, more: str = "") -> str:
    return t(f"tool.count.{noun}{'_one' if count == 1 and not more else ''}", count=f"{count:,}{more}")


def fields(value: Any) -> Text:
    """Named values, one a line, without those that are empty."""
    text = Text()
    if not isinstance(value, dict):
        return Text(plain(value))
    for key, item in value.items():
        if item is None or item in ("", [], {}):
            continue
        shown = plain(item)
        text.append(f"{key}: ", style="bold dim")
        text.append(("\n" + "\n".join(f"  {line}" for line in shown.splitlines()) if "\n" in shown else shown) + "\n")
    text.rstrip()
    return text


def plain(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(item, (str, int, float)) for item in value):
        return ", ".join(map(str, value))
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def shorten(text: Text, limit: int, *, from_end: bool = False) -> Text:
    """At most ``limit`` lines, with a note on how many are left out."""
    text.rstrip()
    lines = text.split("\n")
    hidden = len(lines) - limit
    if hidden <= 0:
        return text
    note = Text(f"… {_count('hidden', hidden)}", style="dim italic")
    kept = [note, *lines[-limit:]] if from_end else [*lines[:limit], note]
    return Text("\n").join(kept)


__all__ = ["ICONS", "Outcome", "call_subject", "fields", "outcome", "plain", "plan_titles", "printed_text", "result_outcome", "result_subject", "running_steps", "shorten", "shown_call"]
