"""Translate Wright's tool calls, plans, choices and history into ACP values.

Pure functions: nothing here touches a session or a connection.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...application.workspace.references import shown_words
from ...domain.model.session.user_text import user_words
from ..i18n import present, t, tool_error_text
from ..rendering.permission import (
    answer_text,
    arrange_choices,
    boundary_text,
    private_memory_text,
)
from ..rendering.tool import left_running, shown_call

MAX_TEXT = 20_000
MAX_TITLE = 160
_OUTPUT_KEYS = ("output", "output_so_far", "content")

_KINDS = {
    "read": "read", "ls": "read", "load_skill": "read", "memory_read": "read", "shell_output": "read", "read_result": "read",
    "edit": "edit", "write": "edit", "notebook_edit": "edit",
    "glob": "search", "grep": "search", "code_lookup": "search", "tool_search": "search", "knowledge_search": "search", "memory_search": "search",
    "web_search": "fetch", "web_fetch": "fetch", "http_request": "fetch",
    "browser_open": "fetch", "browser_read": "fetch", "browser_screenshot": "fetch",
    "shell": "execute",
    "update_plan": "think",
}
_FILE_TOOLS = frozenset({"read", "edit", "write", "notebook_edit", "ls", "glob", "grep", "code_lookup"})
_PATH_ARGUMENTS = ("file", "directory", "path")
_SUBJECT_ARGUMENTS = ("symbol", "file", "pattern", "query", "url", "path", "directory", "question", "task", "name", "command_id", "prompt")
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

Json = dict[str, Any]


def text_block(text: str) -> Json:
    return {"type": "text", "text": text}


def user_message(message_id: str, text: str, images: list[Json]) -> list[Json]:
    """A message of the person: what they wrote, then the pictures that came with it."""
    blocks = [*([text_block(text)] if text else []), *images]
    return [{"sessionUpdate": "user_message_chunk", "messageId": message_id, "content": block} for block in blocks]


def text_content(text: str) -> Json:
    return {"type": "content", "content": text_block(text)}


def clip(text: str, limit: int = MAX_TEXT) -> str:
    """Keep both ends of a long text: commands report errors last."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n{t('acp.truncated', count=len(text) - 2 * half)}\n{text[-half:]}"


def fenced(text: str, language: str = "") -> str:
    """A Markdown code block whose fence the text cannot close."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text.rstrip()}\n{fence}"


def tool_title(name: str, arguments: Json) -> str:
    if name == "shell":
        command, note = str(arguments.get("command") or name), str(arguments.get("description") or "")
        # The first words of a script say nothing about it.
        title = " ".join((note if note and "\n" in command.strip() else command).split())
    else:
        subject = next((str(arguments[key]) for key in _SUBJECT_ARGUMENTS if arguments.get(key)), "")
        title = " ".join(f"{name} {subject}".split())
    return title if len(title) <= MAX_TITLE else title[: MAX_TITLE - 1] + "…"


def absolute(path: str, cwd: Path) -> str:
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def tool_locations(name: str, arguments: Json, cwd: Path) -> list[Json]:
    if name not in _FILE_TOOLS:
        return []
    path = next((arguments[key] for key in _PATH_ARGUMENTS if isinstance(arguments.get(key), str)), "")
    if not path:
        return []
    location: Json = {"path": absolute(path, cwd)}
    line = arguments.get("start_line")
    if type(line) is int and line > 0:
        location["line"] = line
    return [location]


def tool_call(call_id: str, name: str, arguments: Json, cwd: Path) -> Json:
    """The fields that describe a call before it has run."""
    return {
        "toolCallId": call_id,
        "title": tool_title(name, arguments),
        "name": name,
        "kind": _KINDS.get(name, "other"),
        "locations": tool_locations(name, arguments, cwd),
        "rawInput": arguments,
    }


def proposed_diffs(name: str, arguments: Json, cwd: Path, change: Any = None) -> list[Json]:
    """What a file edit is about to do: ``change`` as the approval worked it out, else from the arguments alone."""
    file = arguments.get("file")
    if not isinstance(file, str) or not file:
        return []
    path = absolute(file, cwd)
    if isinstance(change, dict) and isinstance(change.get("diff"), str):
        diffs = patch_diffs(change["diff"], path)
        if diffs:
            return [*diffs, text_content(t("acp.diff_truncated"))] if change.get("diff_truncated") else diffs
    if name == "write":
        old = "" if os.path.exists(path) else None
        return [_diff(path, old, str(arguments.get("content") or ""))]
    if name != "edit":
        return []
    edits = arguments.get("edits")
    edits = edits if isinstance(edits, list) else [arguments]
    return [
        _diff(path, str(item.get("old_text") or ""), str(item.get("new_text") or ""))
        for item in edits if isinstance(item, dict)
    ]


def _diff(path: str, old: str | None, new: str) -> Json:
    return {"type": "diff", "path": path, "oldText": old, "newText": new}


def patch_diffs(patch: str, path: str) -> list[Json]:
    """One diff for each hunk of a unified patch: ACP carries texts, not patches."""
    diffs: list[Json] = []
    old: list[str] = []
    new: list[str] = []
    created = open_hunk = False

    def finish() -> None:
        if open_hunk:
            diffs.append(_diff(path, None if created else "".join(old), "".join(new)))

    for line in patch.splitlines(keepends=True):
        header = _HUNK.match(line)
        if header:
            finish()
            old, new, open_hunk = [], [], True
            created = header[1] == "0" and header[2] == "0"
        elif open_hunk and line[0] in " -+":
            if line[0] != "+":
                old.append(line[1:])
            if line[0] != "-":
                new.append(line[1:])
    finish()
    return diffs


def changed_places(arguments: Json, result: Json, cwd: Path) -> list[Json]:
    """Where a finished edit changed its file, for an editor that follows along."""
    display = result.get("display")
    if not isinstance(display, dict) or not isinstance(display.get("diff"), str):
        return []
    path, places = absolute(str(arguments.get("file") or ""), cwd), []
    line = 0
    waiting = False  # for the first changed line of the hunk
    for text in display["diff"].splitlines():
        header = _HUNK.match(text)
        if header:
            line, waiting = max(1, int(header[3])), True
        elif waiting and text[:1] in {"+", "-"}:
            places.append({"path": path, "line": line})
            waiting = False
        else:
            line += 1
    return places


def result_content(
    name: str, arguments: Json, result: Json, cwd: Path, *, streamed: str = "", live: bool = False,
) -> list[Json]:
    """What a finished call shows: its diffs, its error, or its output.

    ``streamed`` is the output it showed while it ran, which a stopped command does not repeat.
    ``live`` says it finished just now, so a command it left in the background is still there.
    """
    display = result.get("display")
    if isinstance(display, dict) and isinstance(display.get("diff"), str):
        diffs = patch_diffs(display["diff"], absolute(str(arguments.get("file") or ""), cwd))
        if diffs:
            return [*diffs, text_content(t("acp.diff_truncated"))] if display.get("diff_truncated") else diffs
    parts: list[Json] = []
    if not result.get("ok") and result.get("err"):
        parts.append(text_content(clip(tool_error_text(result, fallback=str(result["err"])))))
    review = (result.get("permission_audit") or {}).get("review") or {}
    if review.get("decision") == "allow":
        parts.append(text_content(present(str(review.get("code")), review.get("params") or {}, fallback="")))
    data = result.get("data")
    if parts and isinstance(data, dict) and not any(isinstance(data.get(key), str) for key in _OUTPUT_KEYS):
        data = None  # the error says it in words; the fields are for the model
    output = _output(data) or streamed
    if output:
        parts.append(text_content(fenced(clip(output))))
    if live and isinstance(data, dict) and left_running(data):
        parts.append(text_content(t("tool.in_background")))
    return parts


def _output(data: Any) -> str:
    if data is None or data == "":
        return ""
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        for key in _OUTPUT_KEYS:
            if isinstance(data.get(key), str):
                return data[key]
        for key in ("matches", "entries"):
            if isinstance(data.get(key), list):
                return "\n".join(filter(None, (*map(_place, data[key]), str(data.get("note") or ""))))
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _place(item: Any) -> str:
    """One found file, folder or line."""
    if not isinstance(item, dict) or "path" not in item:
        return json.dumps(item, ensure_ascii=False, default=str)
    if "line" in item:
        return f"{item['path']}:{item['line']}: {item.get('text') or ''}"
    return f"{item['path']}/" if item.get("type") == "directory" else str(item["path"])


def plan_entries(plan: Any) -> list[Json]:
    statuses = {"in_progress": "in_progress", "completed": "completed", "skipped": "completed"}
    steps = plan.get("steps") if isinstance(plan, dict) else None
    entries = []
    for step in steps or ():
        title, note = str(step.get("title") or ""), str(step.get("note") or "")
        entries.append({
            "content": f"{title} ({note})" if note else title,
            "priority": "medium",
            "status": statuses.get(str(step.get("status")), "pending"),
        })
    return entries


def permission_options(prompt: Json) -> list[Json]:
    """The answers an editor offers: this call, this conversation, or no.

    Rules for the whole project or for all projects outlive the conversation, so
    they stay with Wright's own interfaces, which can list and revoke them. An
    editor shows every option at once, so it gets the suggested ones only.
    """
    options = []
    for choice in arrange_choices(prompt)[0]:
        choice_id, lifetime = str(choice.get("id") or ""), choice.get("lifetime", "once")
        if not choice_id or lifetime not in {"once", "session"}:
            continue
        name = answer_text(choice, str(prompt.get("cwd") or ""))
        tasks = (choice.get("resource") or {}).get("tasks")
        if isinstance(tasks, list):
            name = t("acp.batch", count=len(tasks))
        if choice_id == "deny":
            kind = "reject_once"
        elif lifetime == "session":
            kind = "allow_always"
            if choice.get("resource_kind") not in {"file", "directory", "sandbox_network"}:
                name = f"{name} · {choice.get('scope') or ''}".rstrip(" ·")
        else:
            kind = "allow_once"
        options.append({"optionId": choice_id, "name": name, "kind": kind})
    return options


def permission_text(prompt: Json) -> str:
    """Everything the decision depends on, as Markdown. A title alone can hide part of a command."""
    reason = present(str(prompt.get("reason_code") or ""), prompt.get("reason_params") or {}, fallback=str(prompt.get("reason") or ""))
    parts = [private_memory_text(prompt), reason]
    subject = str(prompt.get("command") or prompt.get("http_target") or prompt.get("subject") or "")
    if prompt.get("command_note"):
        parts.append(t("acp.command_note", note=prompt["command_note"]))
    if subject:
        parts.append(fenced(" ".join(filter(None, (str(prompt.get("http_method") or ""), subject)))))
    if prompt.get("cwd") and not prompt.get("in_project_root"):
        parts.append(t("acp.directory", cwd=prompt["cwd"]))
    if prompt.get("command"):
        parts.append(boundary_text(prompt))
    if prompt.get("risk_flags"):
        parts.append(t("acp.risk", risk=", ".join(map(str, prompt["risk_flags"]))))
    for choice in prompt.get("choices") or ():
        if isinstance((choice.get("resource") or {}).get("tasks"), list):
            parts.append(str(choice.get("scope") or ""))
    return "\n\n".join(part for part in parts if part)


def history_updates(timeline: list[Json], cwd: Path, pictures: Callable[[Json], list[Json]]) -> list[Json]:
    """Session updates that show a saved conversation again. ``pictures`` reads the images of a message."""
    updates: list[Json] = []
    for item in timeline:
        text = str(item.get("text") or "")
        if item["kind"] == "text" and item.get("role") == "user":
            updates += user_message(str(item["id"]), shown_words(user_words(text)[0], item.get("quotes") or ()), pictures(item))
        elif item["kind"] == "text" and item.get("role") == "assistant" and text:
            updates.append({"sessionUpdate": "agent_message_chunk", "messageId": str(item["id"]), "content": text_block(text)})
        elif item["kind"] == "reasoning" and text:
            updates.append({"sessionUpdate": "agent_thought_chunk", "messageId": str(item["id"]), "content": text_block(text)})
        elif item.get("call_id") and item["name"] != "update_plan":
            name, arguments = shown_call(item["name"], item.get("arguments"))
            result = item.get("result") or {}
            updates.append({
                "sessionUpdate": "tool_call",
                **tool_call(item["call_id"], name, arguments, cwd),
                "status": "completed" if item.get("phase") == "succeeded" else "failed",
                "content": result_content(name, arguments, result, cwd),
            })
    return updates


__all__ = [
    "changed_places",
    "clip",
    "fenced",
    "history_updates",
    "patch_diffs",
    "permission_options",
    "permission_text",
    "plan_entries",
    "proposed_diffs",
    "result_content",
    "shown_call",
    "text_block",
    "text_content",
    "tool_call",
    "user_message",
]
