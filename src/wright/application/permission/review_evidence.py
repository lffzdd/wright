"""What the reviewer model reads about one action.

The evidence is a single JSON document, so no text inside it can pass for
another part of it. The user's words come from the transcript itself, not from
a compaction summary: a limit such as "don't push yet" must outlive the
summary. What tools returned is left out, because that is where text written
by others enters the conversation; so is what the agent says about its own
actions. Whatever had to be shortened says so.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ...domain.model.session import USER_AUTHORED_SOURCES, Session
from ...domain.model.session.quotes import said_on_pages
from ...domain.model.session.user_text import user_words
from ...domain.model.tool_names import FILE_CHANGE_TOOLS, called_tool
from ...domain.policy.permission.approval import PermissionRequest
from ...domain.policy.permission.credentials import SHELL_READS_OPENLY
from ...domain.policy.permission.scope import is_under

_ACTION_LIMIT = 60_000
_RULES_LIMIT = 12_000
_MESSAGE_LIMIT = 6_000
_OLD_MESSAGE_LIMIT = 500
_MESSAGES_LIMIT = 40_000
_CALLS_SHOWN = 40
_CALL_LIMIT = 1_500
# A file the agent wrote and this action names, such as a script it now runs.
_USED_FILE_LIMIT = 12_000
_FILE_TOOLS = dict.fromkeys(FILE_CHANGE_TOOLS, "file")


class ActionTooLarge(ValueError):
    """The reviewer would see only part of the action, so its answer would not cover the rest."""


@dataclass(frozen=True)
class ReviewContext:
    """What stays the same for a whole conversation."""

    session: Session
    # Who wrote the conversation's "user" messages: the user, or whoever created a scheduled task.
    scheduled: bool = False
    user_instructions: str = ""
    project_rules: str = ""
    remotes: Mapping[str, str] = field(default_factory=dict)


def review_evidence(
    context: ReviewContext, session: Session, request: PermissionRequest, *, attended: bool, connection: str = "",
) -> str:
    action = _action(request, connection)
    named = json.dumps(action, ensure_ascii=False)
    if len(named) > _ACTION_LIMIT:
        raise ActionTooLarge
    omitted: list[str] = []
    delegated = session is not context.session
    evidence: dict[str, Any] = {
        "situation": {
            "acting": "subagent" if delegated else "scheduled task" if context.scheduled else "main agent",
            "user_can_be_asked": attended,
            "workspace": str(session.workspace_dir),
            "git_remotes_when_the_session_started": dict(context.remotes),
        },
        "user_instructions": _clip(context.user_instructions, _RULES_LIMIT, omitted, "the user's instructions"),
        "project_rules": _clip(context.project_rules, _RULES_LIMIT, omitted, "the project rules"),
        "conversation": _conversation(context.session, request.tool_call.id, named, omitted, scheduled=context.scheduled),
    }
    if delegated:
        evidence["subagent"] = {
            "task_written_by_the_agent": _clip(_first_message(session), _MESSAGE_LIMIT, omitted, "the subagent's task"),
            "conversation": _conversation(session, request.tool_call.id, named, omitted, scheduled=True),
        }
    evidence["not_shown"] = omitted
    evidence["action"] = action
    return _visible(json.dumps(evidence, ensure_ascii=False, indent=1))


def _action(request: PermissionRequest, connection: str) -> dict[str, Any]:
    prompt, access = request.prompt, request.access
    action: dict[str, Any] = {
        "tool": prompt.tool_name,
        "arguments": _without_note(prompt.tool_name, request.arguments),
        "operations": sorted(access.operations),
        "directory": request.cwd.value,
        "asked_because": prompt.reason,
        "risk_flags": list(prompt.risk_flags),
        "targets": [
            {
                "kind": item.declaration.kind,
                "operation": item.declaration.operation,
                "value": item.path.value if item.path is not None else str(item.declaration.value),
                **(_place(request, item.path.value) if item.path is not None else {}),
            }
            for item in request.targets if item.declaration.kind != "command"
        ],
    }
    if connection:
        action["connection_the_running_command_wants"] = connection
    if "shell" in access.operations or connection:
        action["runs_in"] = _surroundings(prompt.execution_mode, bool(access.operations & {"network_read", "network_write"}))
    if prompt.publication is not None:
        action["sends"] = dict(prompt.publication)
    return action


def _place(request: PermissionRequest, path: str) -> dict[str, bool]:
    if any(is_under(path, str(folder)) for folder in request.scope.temporary):
        return {"in_workspace": False, "in_temporary_folder": True}
    return {"in_workspace": request.scope.contains(path)}


def _surroundings(execution_mode: str, network: bool) -> str:
    if execution_mode == "host":
        return "the user's machine, without isolation: every file, network and sign-in of the user is in reach"
    reach = "any public host" if network else "no network until each host is approved"
    reads = "reads the computer's files except credentials and " if SHELL_READS_OPENLY else ""
    return f"a sandbox that {reads}writes only in the workspace, authorized directories and temporary folders; {reach}"


def _conversation(
    session: Session, call_id: str, action: str, omitted: list[str], *, scheduled: bool,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for record in list(session.message_records):
        message = record.message
        if record.source in USER_AUTHORED_SOURCES and message.get("role") == "user":
            text, attached = user_words(str(message.get("content") or ""))
            quotes = message.get("quotes") or ()
            said = "\n\n".join(filter(None, (text, said_on_pages(quotes))))
            entry = {"task" if scheduled else "user": said}
            if quotes:
                quoted = "\n\n".join(quote["text"] for quote in quotes)
                entry["quoted_by_user"] = _clip(quoted, _CALL_LIMIT, omitted, "what the user quoted")
            if attached or message.get("attachments"):
                entry["note"] = "attached files are not shown"
            entries.append(entry)
        for call in message.get("tool_calls") or ():
            identity = str(call.get("id") or "") if isinstance(call, dict) else ""
            shown = _call(session, identity, action) if identity != call_id else None
            if shown is not None:
                entries.append(shown)
    return _fit(entries, omitted)


def _call(session: Session, identity: str, action: str) -> dict[str, Any] | None:
    execution = session.tool_executions.get(identity)
    if execution is None:
        return None
    name, result = execution.call.name, execution.result
    audit = (result.permission_audit or {}) if result is not None else {}
    if result is not None and name == "ask_user":
        answer = result.data if isinstance(result.data, dict) else {}
        return {"question_from_agent": str(answer.get("question") or "")[:1000], "user_answer": str(answer.get("answer") or "")}
    if name == "ask_user" or (result is not None and result.ok and audit.get("read_only")):
        return None
    arguments = json.dumps(_without_note(name, execution.call.arguments), ensure_ascii=False)
    limit = _CALL_LIMIT
    written = _written_file(*called_tool(name, execution.call.arguments))
    if written and written in action:
        limit = _USED_FILE_LIMIT
    if len(arguments) > limit:
        arguments = f"{arguments[: limit // 2]} [... {len(arguments) - limit} characters not shown ...] {arguments[-limit // 2:]}"
    # Results are recorded once per step, so a call without one belongs to this step.
    outcome = "same step as the action below" if result is None else _outcome(result.ok, audit)
    return {"agent_action": name, "arguments": arguments, "outcome": outcome}


def _without_note(tool: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
    """The agent's own account of a command must not speak for it."""
    return {key: value for key, value in arguments.items() if (tool, key) != ("shell", "description")}


def _written_file(name: str, arguments: Mapping[str, Any]) -> str:
    path = str(arguments.get(_FILE_TOOLS.get(name, "")) or "")
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _outcome(ok: bool, audit: Mapping[str, Any]) -> str:
    source, decision = audit.get("source"), audit.get("decision")
    if source == "approval":
        return "the user allowed this one" if decision == "allow" else "the user refused it"
    if source == "auto_review" and decision == "deny":
        return "blocked by the reviewer"
    if decision == "deny":
        return "refused by a rule"
    return "ran" if ok else "failed"


def _fit(entries: list[dict[str, Any]], omitted: list[str]) -> list[dict[str, Any]]:
    """Every user message if possible; of the agent's actions, those the next one may build on."""
    actions = [entry for entry in entries if "agent_action" in entry]
    if len(actions) > _CALLS_SHOWN:
        dropped = {id(entry) for entry in actions[:-_CALLS_SHOWN]}
        entries = [entry for entry in entries if id(entry) not in dropped]
        omitted.append(f"{len(dropped)} earlier actions of the agent")
    left = _MESSAGES_LIMIT
    for entry in reversed(entries):  # the newest messages keep the most text
        key = next((name for name in ("user", "task") if name in entry), None)
        if key is None:
            continue
        entry[key] = _clip(entry[key], min(_MESSAGE_LIMIT, max(left, _OLD_MESSAGE_LIMIT)), omitted, "a user message")
        left -= len(entry[key])
    return entries


def _first_message(session: Session) -> str:
    for record in list(session.message_records):
        if record.source in USER_AUTHORED_SOURCES and record.message.get("role") == "user":
            return str(record.message.get("content") or "")
    return ""


def _clip(text: str, limit: int, omitted: list[str], name: str) -> str:
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    omitted.append(f"{len(text) - limit} characters from the middle of {name}")
    return f"{text[:head]} [... not shown ...] {text[head - limit:]}"


def _visible(text: str) -> str:
    """Characters that hide or reorder text stay in their JSON spelling, where they can be seen."""
    return "".join(
        json.dumps(char)[1:-1] if char != "\n" and unicodedata.category(char) in {"Cc", "Cf", "Co", "Cn", "Zl", "Zp"} else char
        for char in text
    )


__all__ = ["ActionTooLarge", "ReviewContext", "review_evidence"]
