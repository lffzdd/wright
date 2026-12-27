"""Project session records into the shared web history shape.

The event ring is not the history store. A turn or terminal run becomes
visible only after its completion event is published, or because it already
existed when this process started.
"""

from __future__ import annotations

from typing import Any

from ...domain.model.session.conversation import USER_INTERJECTION_SOURCE
from ...domain.model.session.run import TERMINAL_RUN_STATUSES
from ...domain.model.session.session import CUT_OFF_REPLY
from ...domain.model.session.user_command import (
    USER_COMMAND_PREFIX,
    USER_COMMAND_SOURCE,
    UserCommand,
    parse_user_command,
)
from ..session_runtime.attachments import public_attachments
from ..session_runtime.tool_projection import tool_phase
from ..session_runtime.wake import WAKE_SOURCE
from ..workspace.references import shown_words

_USER_SOURCE = "user_input"
_NO_MESSAGE: dict[str, Any] = {"text": "", "index": 0, "message_id": "", "attachment_ids": [], "quotes": []}


def _without_storage(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_storage(item)
            for key, item in value.items()
            if key != "storage_path"
        }
    if isinstance(value, list):
        return [_without_storage(item) for item in value]
    return value


def turn_history_id(turn: Any) -> str:
    step_id = str(getattr(turn, "step_id", "") or "")
    if step_id:
        return step_id
    return f"{getattr(turn, 'run_id', '')}:{getattr(turn, 'step', 0)}"


def current_run_id(session: Any) -> str:
    current = getattr(session, "current_run", None)
    run = current() if callable(current) else None
    if run is None:
        active = getattr(session, "active_run", None)
        run = active() if callable(active) else None
    return str(getattr(run, "run_id", "") or "")


def latest_turn_history_id(session: Any, run_id: str = "") -> str | None:
    turns = list(getattr(session, "turns", None) or [])
    if run_id:
        turns = [turn for turn in turns if str(getattr(turn, "run_id", "") or "") == run_id]
    if not turns:
        return None
    return turn_history_id(turns[-1])


def seed_ids(session: Any) -> tuple[set[str], set[str]]:
    turn_ids = {turn_history_id(turn) for turn in getattr(session, "turns", None) or []}
    run_ids = {
        str(run.run_id)
        for run in getattr(session, "runs", {}).values()
        if getattr(run, "status", "") in TERMINAL_RUN_STATUSES
    }
    return turn_ids, run_ids


def project_history(
    session: Any,
    published_turns: set[str],
    published_runs: set[str],
) -> list[dict[str, Any]]:
    records = getattr(session, "message_records", None)
    if not isinstance(records, list):
        records = []
    id_to_index = {record.id: index for index, record in enumerate(records)}
    history: list[dict[str, Any]] = []
    positions: list[int] = []  # where in the conversation each item ends
    covered_runs: set[str] = set()
    for turn in getattr(session, "turns", None) or []:
        if turn.route == "tool_calls":
            continue
        identity = turn_history_id(turn)
        run_id = str(getattr(turn, "run_id", "") or "")
        if identity not in published_turns and run_id not in published_runs:
            continue
        covered_runs.add(run_id)
        parsed = turn.parsed if isinstance(turn.parsed, dict) else {}
        answer = parsed.get("final_answer")
        if answer is None:  # a stopped turn has only the part that was already shown
            answer = parsed.get("content") or ""
        if not isinstance(answer, str):
            answer = str(answer)
        status = "failed" if turn.route == "invalid" or turn.error else "completed"
        run_status = getattr(getattr(session, "runs", {}).get(run_id), "status", "")
        if run_status in {"cancelled", "interrupted"}:
            status = run_status
        elif parsed.get("finish_reason") == CUT_OFF_REPLY:
            status = "interrupted"  # its process was killed, so its run was never closed
        assistant = answer.strip() or str(turn.error or "")
        position = id_to_index.get(turn.message_id, 0)
        # A turn that an event started answers no message of its own.
        woken = getattr(getattr(session, "runs", {}).get(run_id), "source", "") == WAKE_SOURCE
        user_text = _NO_MESSAGE if woken else _user_text(records, position)
        attachments = public_attachments(session, user_text["attachment_ids"])
        item: dict[str, Any] = {
            "turn_id": identity,
            "run_id": run_id,
            "message_id": user_text["message_id"],
            "status": status,
            "user": user_text["text"],
            "assistant": assistant,
        }
        if added := _added(records, max(user_text["index"], positions[-1] if positions else 0), position):
            item["added"] = added
        usage = getattr(turn, "usage", None)
        if usage is not None:
            item["usage"] = {
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
            }
        if attachments:
            item["attachments"] = attachments
        if user_text["quotes"]:
            item["quotes"] = user_text["quotes"]
        tools = _run_tools(session, run_id)
        if tools:
            item["tools"] = tools
        history.append(item)
        positions.append(position)
    # Runs without a reply have no turn, and stand where the person sent their message.
    order = {str(run_id): number for number, run_id in enumerate(getattr(session, "runs", {}))}
    for run in getattr(session, "runs", {}).values():
        run_id = str(run.run_id)
        if run_id in covered_runs or run_id not in published_runs:
            continue
        if run.status not in TERMINAL_RUN_STATUSES:
            continue
        place = next((at for at, item in enumerate(history) if order.get(item["run_id"], -1) > order[run_id]), len(history))
        woken = getattr(run, "source", "") == WAKE_SOURCE
        last = positions[place - 1] if place else -1
        sent = max(last, 0) if woken else _sent_at(records, str(run.goal or ""), last)
        end = _next_message(records, sent)
        # That it was cancelled says the status; the error is for the log.
        assistant = str(run.result or ("" if run.status == "cancelled" else run.error) or "")
        item = {
            "turn_id": run_id,
            "run_id": run_id,
            "status": run.status,
            "user": "" if woken else str(run.goal or ""),
            "assistant": assistant,
        }
        message = records[sent].message if not woken and sent < len(records) else {}
        if (quotes := message.get("quotes")) and message.get("content") in ("", run.goal):
            # Without words of the person, the goal repeats what they quoted.
            item.update(user=message["content"], quotes=quotes)
        if added := _added(records, sent, end):
            item["added"] = added
        tools = _run_tools(session, run_id)
        if tools:
            item["tools"] = tools
        history.insert(place, item)
        positions.insert(place, end - 1)
    for index, record in enumerate(records):
        command = parse_user_command(record.message.get("content")) if record.source == USER_COMMAND_SOURCE else None
        if command is not None:
            place = next((at for at, position in enumerate(positions) if position > index), len(positions))
            history.insert(place, _command_entry(command))
            positions.insert(place, index)
    return history


def command_result(item: dict[str, Any]) -> dict[str, Any]:
    """How a command of the person ended, in the shape of a shell call's result."""
    ok = item.get("status") == "completed"
    code = item.get("exit_code")
    error = f"Command exited with code {code}" if code else str(item.get("note") or item.get("status") or "")
    return {
        "ok": ok, "err": "" if ok else error,
        "data": {"output": item.get("output") or "", "returncode": code},
    }


def _command_entry(command: UserCommand) -> dict[str, Any]:
    """A command the person ran, as an entry with one shell call and no answer."""
    result = command_result(command.item())
    return {
        "turn_id": command.id, "run_id": "", "status": "completed",
        "user": f"{USER_COMMAND_PREFIX}{command.command}", "assistant": "",
        "tools": [{
            "call_id": command.id, "name": "shell", "arguments": {"command": command.command},
            "phase": "succeeded" if result["ok"] else "failed", **result,
        }],
    }


def _user_text(records: list[Any], start: int) -> dict[str, Any]:
    """Nearest real user message. Source is the identity, not the text shape."""

    for index in range(start - 1, -1, -1):
        record = records[index]
        if getattr(record, "source", "") != _USER_SOURCE:
            continue
        message = record.message
        if message.get("role") != "user":
            continue
        text = message.get("content", "")
        if not isinstance(text, str):
            text = ""
        attachment_ids = message.get("attachments", [])
        return {
            "text": text.strip(),
            "index": index,
            "message_id": record.id,
            "attachment_ids": attachment_ids if isinstance(attachment_ids, list) else [],
            "quotes": message.get("quotes") or [],
        }
    return _NO_MESSAGE


def _sent_at(records: list[Any], goal: str, after: int) -> int:
    """Where the message of a run is: the first one with its text behind ``after``, or the first one."""
    asked = [
        index for index in range(max(after + 1, 0), len(records)) if getattr(records[index], "source", "") == _USER_SOURCE
    ]
    same = (index for index in asked if str(records[index].message.get("content") or "").strip() == goal.strip())
    return next(same, asked[0] if asked else len(records))


def _next_message(records: list[Any], index: int) -> int:
    return next((at for at in range(index + 1, len(records)) if getattr(records[at], "source", "") == _USER_SOURCE), len(records))


def _added(records: list[Any], start: int, end: int) -> list[str]:
    """What the person wrote while the run worked."""
    texts = (
        shown_words(str(record.message.get("content") or ""), record.message.get("quotes") or ()).strip()
        for record in records[start:end] if getattr(record, "source", "") == USER_INTERJECTION_SOURCE
    )
    return [text for text in texts if text]


def _run_tools(session: Any, run_id: str) -> list[dict[str, Any]]:
    run = getattr(session, "runs", {}).get(run_id)
    if run is None:
        return []
    tools: list[dict[str, Any]] = []
    executions = getattr(session, "tool_executions", {})
    for call_id in getattr(run, "tool_execution_ids", []):
        execution = executions.get(call_id)
        if execution is None:
            continue
        tool: dict[str, Any] = {
            "call_id": execution.call.id,
            "name": execution.call.name,
            "arguments": dict(execution.call.arguments),
            "phase": tool_phase(execution.status),
        }
        if execution.result is not None:
            tool.update(_without_storage(execution.result.to_dict()))
        tools.append(tool)
    return tools
