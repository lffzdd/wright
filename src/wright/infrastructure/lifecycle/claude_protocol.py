"""What a hook written for Claude Code is told, and what its answer means here.

Such a hook knows other names for tools and their arguments. A guard must see
every call it was written for, so a tool of Wright that does the work of one of
theirs is shown as that one, a push included.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ...domain.model.claude_hooks import ClaudeHook, command_subjects
from ...domain.model.lifecycle import (
    HookDecision,
    HookExecutionError,
    LifecycleEvent,
)
from ...domain.model.mcp import MCP_TOOL_PREFIX

_MAX_TEXT = 10_000
_MODES = {"bypass": "bypassPermissions"}
# Their arguments and ours, for each tool that has a counterpart.
_FIELDS: dict[str, dict[str, str]] = {
    "shell": {"command": "command", "timeout": "timeout", "run_in_background": "run_in_background"},
    "write": {"file_path": "file", "content": "content"},
    "edit": {"file_path": "file", "old_string": "old_text", "new_string": "new_text", "replace_all": "replace_all"},
    "notebook_edit": {
        "notebook_path": "file", "cell_id": "cell_id", "new_source": "new_source", "cell_type": "cell_type", "edit_mode": "edit_mode",
    },
    "read": {"file_path": "file", "offset": "start_line"},
    "glob": {"pattern": "pattern", "path": "directory"},
    "grep": {"pattern": "pattern", "path": "path", "glob": "glob"},
    "ls": {"path": "directory"},
    "web_fetch": {"url": "url"},
    "web_search": {"query": "query"},
    "spawn_agent": {"prompt": "task", "description": "title", "subagent_type": "agent", "run_in_background": "run_in_background"},
}
# The first name is the usual one; the others are what older or newer hooks look for.
_NAMES: dict[str, tuple[str, ...]] = {
    "shell": ("Bash",), "write": ("Write",), "edit": ("Edit", "MultiEdit"), "notebook_edit": ("NotebookEdit",), "read": ("Read",), "glob": ("Glob",), "grep": ("Grep",),
    "ls": ("LS",), "web_fetch": ("WebFetch",), "web_search": ("WebSearch",), "spawn_agent": ("Agent", "Task"),
    "ask_user": ("AskUserQuestion",), "load_skill": ("Skill",), "update_plan": ("TodoWrite",),
    "shell_output": ("BashOutput", "TaskOutput"), "shell_kill": ("KillShell", "TaskStop"),
    "git_push": ("Bash",), "create_pull_request": ("Bash",),
}
_PATHS = frozenset({"file_path", "notebook_path", "path"})
_PLAIN_CONTEXT = frozenset({"SessionStart", "UserPromptSubmit"})
_BLOCKING = frozenset({"PreToolUse", "UserPromptSubmit", "Stop", "SubagentStop"})


@dataclass(frozen=True)
class ClaudeCall:
    """One tool call in their words."""

    names: tuple[str, ...]
    arguments: dict[str, Any]
    subjects: tuple[str, ...]


def claude_call(tool: str, arguments: Mapping[str, Any], cwd: Path, plugin: str = "") -> ClaudeCall:
    names = _NAMES.get(tool, (tool,))
    if tool in {"git_push", "create_pull_request"}:
        words = ["git", "push", str(arguments.get("remote") or "origin")] if tool == "git_push" else ["gh", "pr", "create"]
        if tool == "create_pull_request":
            for name in ("title", "body", "base"):
                words += [f"--{name}", str(arguments.get(name) or "")]
        command = shlex.join(words)
        return ClaudeCall(names, {"command": command}, tuple(command_subjects(command)))
    if tool.startswith(MCP_TOOL_PREFIX) and plugin:
        server, _, name = tool.removeprefix(MCP_TOOL_PREFIX).partition("__")
        own = re.sub(r"[^A-Za-z0-9_-]", "-", plugin)
        if server == own or server.startswith(f"{own}-"):
            names = (tool, f"{MCP_TOOL_PREFIX}plugin_{plugin}_{server.removeprefix(own).lstrip('-') or plugin}__{name}")
    fields = _FIELDS.get(tool)
    if fields is None:
        shown = dict(arguments)
        if tool == "load_skill":
            shown = {"skill": arguments.get("skill_id", "")}
        return ClaudeCall(names, shown, tuple(value for value in shown.values() if isinstance(value, str)))
    shown = {theirs: arguments[ours] for theirs, ours in fields.items() if ours in arguments}
    for key in _PATHS & set(shown):
        shown[key] = str(cwd / Path(str(shown[key])).expanduser())
    subjects = [value for value in shown.values() if isinstance(value, str)]
    if tool == "shell":
        if isinstance(shown.get("timeout"), (int, float)):
            shown["timeout"] = shown["timeout"] * 1000
        subjects = command_subjects(str(shown.get("command", "")))
    elif tool == "grep":
        shown["-i"] = arguments.get("case_sensitive") is False
    elif tool == "web_fetch":
        shown["prompt"] = ""
        subjects.append(_domain(shown))
    elif tool == "spawn_agent":
        shown.setdefault("subagent_type", "general-purpose")
        subjects = [str(shown["subagent_type"])]
    elif tool == "edit" and isinstance(arguments.get("edits"), list):
        edits = [
            {"old_string": item.get("old_text", ""), "new_string": item.get("new_text", ""), "replace_all": bool(item.get("replace_all"))}
            for item in arguments["edits"] if isinstance(item, Mapping)
        ]
        # A hook that only knows single edits still finds all of the new text.
        shown.update(edits=edits, old_string="\n".join(item["old_string"] for item in edits),
                     new_string="\n".join(item["new_string"] for item in edits))
    file = shown.get("file_path") or shown.get("notebook_path")
    if file:
        path = Path(file)
        subjects = [str(path), path.name]
        if path.is_relative_to(cwd):
            subjects += [relative := path.relative_to(cwd).as_posix(), f"./{relative}", f"/{relative}"]
    return ClaudeCall(names, shown, tuple(subjects))


def _domain(shown: Mapping[str, Any]) -> str:
    found = re.match(r"[a-z]+://([^/:?#]+)", str(shown.get("url", "")), re.IGNORECASE)
    return f"domain:{found[1] if found else ''}"


def wright_arguments(tool: str, original: Mapping[str, Any], shown: Mapping[str, Any], updated: Mapping[str, Any]) -> dict[str, Any] | None:
    """Our arguments after a hook changed theirs, or nothing when it changed nothing.

    Raises ``HookExecutionError`` for a change that cannot be carried over; the
    call must not run as if the hook had agreed to it.
    """
    if all(updated.get(key) == value for key, value in shown.items()):
        return None
    if tool in {"git_push", "create_pull_request"}:
        raise HookExecutionError("a hook cannot rewrite a push or a pull request")
    fields = _FIELDS.get(tool)
    if fields is None:
        return dict(updated)
    result = dict(original)
    if "edits" in shown:
        if any(updated.get(key) != shown[key] for key in ("old_string", "new_string")):
            raise HookExecutionError("a hook that rewrites several edits must change “edits”")
        if updated.get("edits") != shown["edits"]:
            result["edits"] = [
                {"old_text": item.get("old_string", ""), "new_text": item.get("new_string", ""),
                 **({"replace_all": True} if item.get("replace_all") else {})}
                for item in updated.get("edits") or () if isinstance(item, Mapping)
            ]
        fields = {"file_path": "file"}
    for theirs, ours in fields.items():
        if theirs not in updated:
            result.pop(ours, None)
        elif updated[theirs] != shown.get(theirs):
            value = updated[theirs]
            result[ours] = max(1, round(value / 1000)) if theirs == "timeout" and isinstance(value, (int, float)) else value
    return result


def happens(hook: ClaudeHook, event: str, payload: Mapping[str, Any]) -> bool:
    """Whether what happened in Wright is the event the hook waits for."""
    if event in {"agent_stop", "subagent_stop"}:
        return payload.get("status") == "completed"
    if event in {"pre_compact", "post_compact"}:
        # Folding old tool results is no compaction in their sense.
        return payload.get("kind") == "summary"
    if event == "tool_failure":
        data = _result(payload).get("data")
        # A call that was refused never ran, so nothing failed.
        return not (isinstance(data, Mapping) and data.keys() & {"hook", "permission", "egress"})
    return True


def targets(hook: ClaudeHook, event: str, payload: Mapping[str, Any], call: ClaudeCall | None) -> tuple[str, ...]:
    """What the hook's matcher is compared with."""
    if call is not None:
        return call.names
    if hook.event == "SessionStart":
        return ("compact" if event == "post_compact" else "resume" if payload.get("resumed") else "startup",)
    if hook.event in {"PreCompact", "PostCompact"}:
        return (str(payload.get("trigger") or "auto"),)
    if hook.event in {"SubagentStart", "SubagentStop"}:
        return (str(payload.get("agent_type") or "general-purpose"),)
    return ("",)


def hook_input(hook: ClaudeHook, event: LifecycleEvent, call: ClaudeCall | None, name: str, common: Mapping[str, Any]) -> dict[str, Any]:
    payload = event.payload
    mode = str(common.get("permission_mode") or "default")
    told: dict[str, Any] = {**common, "permission_mode": _MODES.get(mode, mode), "session_id": event.session_id, "hook_event_name": hook.event}
    if event.agent_task_id is not None:
        told.update(agent_id=event.agent_task_id, agent_type=str(payload.get("agent_type") or "general-purpose"))
    if call is not None:
        told.update(tool_name=name, tool_input=call.arguments, tool_use_id=str(payload.get("tool_call_id") or ""))
    if hook.event == "PostToolUse":
        told["tool_response"] = _tool_response(str(payload.get("tool_name")), call, _result(payload))
    elif hook.event == "PostToolUseFailure":
        told.update(error=_error(payload), is_interrupt=payload.get("status") == "cancelled")
    elif hook.event == "UserPromptSubmit":
        told["prompt"] = str(payload.get("prompt") or "")
    elif hook.event == "SessionStart":
        told["source"] = name
    elif hook.event in {"Stop", "SubagentStop"}:
        told.update(stop_hook_active=bool(payload.get("stop_hook_active")), last_assistant_message=str(payload.get("final_answer") or ""))
    elif hook.event in {"PreCompact", "PostCompact"}:
        told.update(trigger=name, custom_instructions=str(payload.get("instructions") or ""))
    return told


def read_answer(hook: ClaudeHook, code: int, out: str, err: str) -> HookDecision:
    """What a finished hook said. ``updated_input`` is still in their words."""
    out, err = out.strip(), err.strip()
    answer = _json(out) if out.startswith("{") else None
    if code == 2:
        if hook.event in {"Stop", "SubagentStop", "UserPromptSubmit"} and not out and re.search(r"No such file|can't open", err):
            raise HookExecutionError(f"hook exited 2: {err[:1_000]}")
        said = _from_json(hook, answer) if answer is not None else HookDecision()
        if hook.background:
            # Nobody waited, so there is nothing left to refuse. The message still counts.
            text = "\n".join(filter(None, (said.additional_context, err or said.reason or out)))
            return replace(said, decision="deny" if hook.wakes else "allow", reason="", additional_context=_bounded(text))
        if hook.event in _BLOCKING:
            return replace(said, decision="deny", reason=_bounded(err or said.reason or "blocked by a hook"), permission="", updated_input=None)
        if hook.event in {"PostToolUse", "PostToolUseFailure"}:
            return replace(said, additional_context=_bounded("\n".join(filter(None, (said.additional_context, err or out)))))
        return said
    if code != 0 and answer is None:
        raise HookExecutionError(f"hook exited {code}: {err[:1_000]}")
    if out.startswith("{") and answer is None:
        raise HookExecutionError("hook returned invalid JSON")
    if answer is not None:
        return _from_json(hook, answer)
    return HookDecision(additional_context=_bounded(out)) if hook.event in _PLAIN_CONTEXT else HookDecision()


def _from_json(hook: ClaudeHook, answer: Mapping[str, Any]) -> HookDecision:
    specific = answer.get("hookSpecificOutput")
    specific = specific if isinstance(specific, Mapping) else {}
    context, notice = _text(specific.get("additionalContext")), _text(answer.get("systemMessage"))
    decision = HookDecision(additional_context=_bounded(context), notice=_bounded(notice))
    if answer.get("continue") is False:
        reason = _text(answer.get("stopReason")) or "a hook ended the turn"
        # A prompt that is refused has no turn to end.
        return replace(decision, stop=True, reason=_bounded(reason), decision="deny" if hook.event == "UserPromptSubmit" else "allow")
    verdict, reason = answer.get("decision"), _text(answer.get("reason"))
    if hook.event == "PreToolUse":
        verdict = specific.get("permissionDecision") or {"approve": "allow", "block": "deny"}.get(str(verdict), "")
        reason = _text(specific.get("permissionDecisionReason")) or reason
        if verdict == "deny":
            return replace(decision, decision="deny", reason=_bounded(reason or notice or "blocked by a hook"))
        updated = specific.get("updatedInput")
        return replace(
            decision, permission=verdict if verdict in {"allow", "ask"} else "", reason=_bounded(reason),
            updated_input=dict(updated) if isinstance(updated, Mapping) else None,
        )
    if verdict == "block":
        if hook.event in _BLOCKING:
            return replace(decision, decision="deny", reason=_bounded(reason or "blocked by a hook"))
        return replace(decision, additional_context=_bounded("\n".join(filter(None, (reason, context)))))
    return decision


def _tool_response(tool: str, call: ClaudeCall | None, result: Mapping[str, Any]) -> Any:
    data = result.get("data")
    shown = call.arguments if call is not None else {}
    if tool == "shell" and isinstance(data, Mapping):
        return {"stdout": data.get("output", data.get("output_so_far", "")), "stderr": "", "interrupted": False, "isImage": False}
    if tool == "write":
        return {"filePath": shown.get("file_path", ""), "type": "create", "content": shown.get("content", "")}
    if tool == "edit":
        return {"filePath": shown.get("file_path", ""), "oldString": shown.get("old_string", ""), "newString": shown.get("new_string", "")}
    return data if data is not None else {"content": result.get("summary", "")}


def _result(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    result = payload.get("result")
    return result if isinstance(result, Mapping) else {}


def _error(payload: Mapping[str, Any]) -> str:
    result = _result(payload)
    data = result.get("data")
    output = data.get("output") if isinstance(data, Mapping) else ""
    return "\n".join(filter(None, (str(result.get("err") or ""), str(output or ""))))


def _json(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _bounded(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else f"{text[:_MAX_TEXT]}\n[The hook said more; {len(text) - _MAX_TEXT} characters were left out.]"


__all__ = ["ClaudeCall", "claude_call", "happens", "hook_input", "read_answer", "targets", "wright_arguments"]
