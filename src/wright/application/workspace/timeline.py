"""Ordered execution timeline projected from session records.

Item identity comes from message ids and tool call ids. Text in a transcript
does not by itself mark a sub-agent or a tool as finished.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Mapping
from itertools import accumulate
from typing import Any

from ...core.logger import get_logger
from ...domain.model.agent.control import result_preview
from ...domain.model.session import (
    COMPACT_SUMMARY_SOURCE,
    TERMINAL_RUN_STATUSES,
    USER_AUTHORED_SOURCES,
    USER_INTERJECTION_SOURCE,
    DelegatedTranscript,
    compact_summary_text,
    without_worktree_note,
)
from ...domain.model.session.block_marks import BLOCKS_KEY
from ...domain.model.session.imported import SESSION_IMPORTED_SOURCE, imported_from
from ...domain.model.session.moved import SESSION_MOVED_SOURCE, moved_fields
from ...domain.model.session.side import MAIN_CONVERSATION_SOURCE
from ...domain.model.session.user_command import USER_COMMAND_SOURCE, parse_user_command
from ...domain.model.tool_names import FILE_CHANGE_TOOLS, called_tool
from ..session_runtime.attachments import public_attachments
from ..session_runtime.tool_projection import public_tool_result, tool_phase
from ..session_runtime.wake import WAKE_SOURCE, saved_wake_fields
from .journal import SessionChangeJournal

logger = get_logger(__name__)

_SHELL = frozenset({"shell"})
# Directory-level tools: their target is a folder, not a file to preview.
_LIST = frozenset({"ls", "glob"})


def project_timeline(
    session: Any, pending: list[dict[str, Any]] | None = None,
    *, live_turn: dict[str, Any] | None = None, live_command: dict[str, Any] | None = None, stopped: bool = False,
) -> list[dict[str, Any]]:
    """``stopped`` says no process is working on the session, so a Run still marked
    running was cut off when its process ended."""
    records = getattr(session, "message_records", None)
    if not isinstance(records, list):
        return []
    executions = getattr(session, "tool_executions", {}) or {}
    items: list[dict[str, Any]] = []
    seen_calls: set[str] = set()
    # How long each model step thought, by the assistant record it produced.
    reasoning_ms = {
        turn.message_id: turn.parsed.get("reasoning_ms")
        for turn in getattr(session, "turns", []) or []
        if isinstance(getattr(turn, "parsed", None), dict)
    }
    for index, record in enumerate(records):
        message = getattr(record, "message", {}) or {}
        role = message.get("role")
        source = getattr(record, "source", "")
        if source == MAIN_CONVERSATION_SOURCE:
            continue
        if source == COMPACT_SUMMARY_SOURCE:
            # Everything above was summarized; requests start here.
            items.append({
                "id": getattr(record, "id", f"compaction:{index}"),
                "kind": "compaction",
                "text": compact_summary_text(_text(message)),
                "order": index,
            })
        elif source == USER_COMMAND_SOURCE:
            command = parse_user_command(message.get("content"))
            if command is not None:
                items.append({**command.item(), "order": index})
        elif source == SESSION_MOVED_SOURCE:
            if (moved := moved_fields(message.get("content"))) is not None:
                items.append({"id": getattr(record, "id", f"moved:{index}"), "kind": "moved", **moved, "order": index})
        elif source == SESSION_IMPORTED_SOURCE:
            items.append({
                "id": getattr(record, "id", f"imported:{index}"), "kind": "imported",
                "tool": imported_from(message.get("content")), "order": index,
            })
        elif source == WAKE_SOURCE:
            items.append({
                "id": getattr(record, "id", f"wake:{index}"), "kind": "wake",
                **saved_wake_fields(message.get("content")), "order": index,
            })
        elif role == "user" and source in USER_AUTHORED_SOURCES:
            item = {
                "id": getattr(record, "id", f"user:{index}"),
                "kind": "text",
                "role": "user",
                "text": _text(message),
                "order": index,
            }
            if images := public_attachments(session, message.get("attachments")):
                item["attachments"] = images
            if quotes := message.get("quotes"):
                item["quotes"] = quotes
            if isinstance(mark := message.get(BLOCKS_KEY), dict):
                item["blocks"] = mark
            if source == USER_INTERJECTION_SOURCE:
                # Sent while the turn ran; it belongs to that turn's Run.
                item["interjection"] = True
            items.append(item)
        elif role == "assistant":
            record_id = getattr(record, "id", f"assistant:{index}")
            reasoning = str(message.get("reasoning") or message.get("reasoning_content") or "").strip()
            if reasoning:
                item = {
                    "id": f"{record_id}:reason",
                    "kind": "reasoning",
                    "role": "assistant",
                    "text": reasoning,
                    "order": index,
                }
                duration = reasoning_ms.get(record_id)
                if isinstance(duration, int) and not isinstance(duration, bool) and duration >= 0:
                    item["duration_ms"] = duration
                items.append(item)
            text = _text(message)
            if text:
                item = {
                    "id": record_id,
                    "kind": "text",
                    "role": "assistant",
                    "text": text,
                    "order": index,
                }
                items.append(item)
            for call in message.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                call_id = str(call.get("id") or "")
                execution = executions.get(call_id)
                if call_id and execution is not None and call_id not in seen_calls:
                    items.append(_tool_item(execution, index))
                    seen_calls.add(call_id)
    ordered = sorted(
        executions.values(),
        key=lambda item: (getattr(item, "step", 0), str(getattr(getattr(item, "call", None), "id", ""))),
    )
    for offset, execution in enumerate(ordered):
        call_id = str(getattr(getattr(execution, "call", None), "id", ""))
        if call_id in seen_calls:
            continue
        items.append(_tool_item(execution, len(records) + offset))
    items = _with_run_outcomes(session, items, stopped=stopped)
    # The live fold owns this turn until its terminal event. Records may already
    # contain a completed model step, so replace the suffix rather than append
    # another copy of its reasoning and tools. The boundary is captured before
    # the user command starts, not inferred from possibly repeated prompt text.
    if live_turn is not None:
        start = live_turn.get("message_index")
        timeline = live_turn.get("timeline")
        # Only a real index is a split point. bool is an int subclass, and a
        # fold without this boundary must not drop earlier history.
        if type(start) is int and isinstance(timeline, list):
            session_start = getattr(session, "active_turn_start_message_index", None)
            if type(session_start) is int and session_start > start:
                start = session_start
            items = [item for item in items if item.get("order", 0) < start]
            items.extend(timeline)
    if live_command is not None and all(item["id"] != live_command["id"] for item in items):
        items.append({**live_command, "order": len(records)})
    for offset, interaction in enumerate(pending or []):
        items.append({
            "id": str(interaction.get("request_id") or f"approval:{offset}"),
            "kind": "approval",
            "phase": "pending",
            "interaction": interaction,
            "order": len(records) + len(ordered) + offset,
        })
    return items


_UNSUCCESSFUL = frozenset({"failed", "cancelled", "interrupted"})


def _rounds_by_run(session: Any) -> Counter[str]:
    return Counter(str(getattr(turn, "run_id", "") or "") for turn in getattr(session, "turns", None) or [])


_FILES_LISTED = 100


def _run_changes(session: Any, runs: Iterable[Any]) -> dict[str, dict[str, Any]]:
    """What each run did to the files, its commands and subagents included; a run that left no record is absent."""
    calls: dict[str, set[str]] = {str(getattr(run, "run_id", "") or ""): set() for run in runs}
    for call_id, execution in (getattr(session, "tool_executions", None) or {}).items():
        # What a subagent changes is recorded under the call that started it.
        if (run_id := str(getattr(execution, "run_id", "") or "")) in calls:
            calls[run_id].add(call_id)
    if not any(calls.values()):
        return {}
    try:
        found = SessionChangeJournal(session).changes_by_group(calls)
    except (AttributeError, OSError, ValueError):  # the turn itself is worth more than this list
        logger.debug("no change record for the finished turns", exc_info=True)
        return {}
    return {run_id: _change_list(changes) for run_id, changes in found.items()}


def _last_turn_calls(session: Any) -> set[str]:
    runs = [
        run for run in (getattr(session, "runs", {}) or {}).values()
        if getattr(run, "source", "") in {"user_input", WAKE_SOURCE}
    ]
    if not runs:
        return set()
    return {
        call_id for call_id, execution in (getattr(session, "tool_executions", None) or {}).items()
        if execution.run_id == runs[-1].run_id
    }


def last_turn_changes(session: Any) -> dict[str, Any]:
    """What the newest turn did to the files, in the shape of the session's own list."""
    return {"scope": "turn", "changes": SessionChangeJournal(session).turn_changes(_last_turn_calls(session))}


def last_turn_patch(session: Any, path: str) -> dict[str, Any]:
    return SessionChangeJournal(session).turn_patch(path, _last_turn_calls(session))


def _change_list(changes: list[dict[str, Any]]) -> dict[str, Any]:
    # A renamed file is one file, under its new name.
    # Files the agent edited itself come before what its commands wrote: a build can write hundreds.
    kept = sorted((change for change in changes if not change.get("new_path")),
                  key=lambda change: all(call.get("tool_name") == "shell" for call in change["calls"]))
    return {
        "count": len(kept),
        "additions": sum(change["additions"] for change in kept),
        "deletions": sum(change["deletions"] for change in kept),
        "files": [
            {
                "path": change["path"], "kind": change["kind"],
                "additions": change["additions"], "deletions": change["deletions"],
                **({"binary": True} if change["binary"] else {}),
                **({"renamed_from": change["old_path"]} if change.get("old_path") else {}),
            }
            for change in kept[:_FILES_LISTED]
        ],
    }


def run_result_fields(
    run: Any, session: Any, rounds_by_run: Counter[str] | None = None,
    changes_by_run: Mapping[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Elapsed, usage, model-round count and changed files for a finished run's result row.

    Pass ``rounds_by_run`` and ``changes_by_run`` when asking about many runs, so the
    steps are counted and the change journal is read once.
    """
    fields: dict[str, Any] = {}
    started = getattr(run, "started_at", None)
    ended = getattr(run, "ended_at", None)
    if isinstance(started, (int, float)) and isinstance(ended, (int, float)) and ended >= started:
        fields["turn_elapsed_ms"] = int((ended - started) * 1000)
    usage = getattr(run, "usage", None) or {}
    if isinstance(usage, dict):
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        cache_read = int(usage.get("cache_read_tokens") or 0)
        if prompt or completion or cache_read:
            turn_usage: dict[str, Any] = {"input_tokens": prompt, "output_tokens": completion}
            if cache_read:
                turn_usage["cache_read_tokens"] = cache_read
            for name in ("cache_write_tokens", "reasoning_tokens"):
                if int(usage.get(name) or 0):
                    turn_usage[name] = int(usage[name])
            unpriced = int(usage.get("unpriced_requests") or 0)
            cost = usage.get("cost_usd")
            if unpriced == 0 and isinstance(cost, (int, float)) and cost:
                turn_usage["cost_usd"] = float(cost)
            fields["turn_usage"] = turn_usage
    run_id = str(getattr(run, "run_id", "") or "")
    rounds = (_rounds_by_run(session) if rounds_by_run is None else rounds_by_run)[run_id]
    if rounds:
        fields["model_turns"] = rounds
    changes = (_run_changes(session, [run]) if changes_by_run is None else changes_by_run).get(run_id)
    if changes is not None:
        fields["turn_changes"] = changes
    return fields


def _turn_positions(items: list[dict[str, Any]]) -> list[int]:
    """Where each turn starts: with a message of the person, or with what woke the agent."""
    return [
        index for index, item in enumerate(items)
        if item.get("kind") == "wake"
        or (item.get("kind") == "text" and item.get("role") == "user" and not item.get("interjection"))
    ]


def _turn_end(items: list[dict[str, Any]], end: int) -> int:
    """A turn ends before a compaction marker, a move or a command of the person after it; those belong to no turn."""
    while end > 0 and items[end - 1].get("kind") in {"compaction", "command", "moved", "imported"}:
        end -= 1
    return end


def _failure_code(run: Any) -> dict[str, Any]:
    code = getattr(run, "error_code", "")
    return {"code": code, "params": dict(run.error_params)} if code else {}


def _run_status(run: Any, stopped: bool) -> str:
    status = str(getattr(run, "status", ""))
    return "interrupted" if stopped and status not in TERMINAL_RUN_STATUSES else status


def _turns_of_runs(session: Any, items: list[dict[str, Any]], positions: list[int], runs: list[Any]) -> list[int | None]:
    """Which turn each run belongs to, as an index into ``positions``; None for one whose message is not recorded.

    A run that got a reply is placed by it. Any other takes the newest turn left between
    its neighbours, as runs are created in the order turns start.
    """
    starts = [items[position].get("order", 0) for position in positions]
    recorded = {getattr(record, "id", ""): index for index, record in enumerate(session.message_records)}
    replied: dict[str, int] = {}
    for turn in getattr(session, "turns", None) or []:
        index = recorded.get(getattr(turn, "message_id", ""))
        if index is not None:
            replied.setdefault(str(getattr(turn, "run_id", "") or ""), bisect_right(starts, index) - 1)
    known = [replied.get(str(getattr(run, "run_id", "") or "")) for run in runs]
    # The newest turn that is taken by a run before each one.
    older = list(accumulate((-1 if place is None else place for place in known), max, initial=-1))
    begun = getattr(session, "active_turn_start_message_index", 0)
    found: list[int | None] = [None] * len(runs)
    free = len(positions)
    for index in reversed(range(len(runs))):
        place = known[index]
        if place is None:
            place = free - 1
            starting = index == len(runs) - 1 and str(getattr(runs[index], "status", "")) not in TERMINAL_RUN_STATUSES
            if place <= older[index] or (starting and starts[place] < begun):
                continue
        if place >= 0:
            found[index] = free = place
    return found


def _with_run_outcomes(
    session: Any, items: list[dict[str, Any]], *, stopped: bool = False,
) -> list[dict[str, Any]]:
    """Insert one status item where each failed or cancelled turn ended.

    Terminal runs also stamp elapsed, usage and model-round count on the last
    item of their turn so the result row can show them. Completed runs do not
    get a status item. One that ended before its message was recorded, such as
    one a hook refused, has its status after the turn before it.
    """
    runs = [
        run for run in (getattr(session, "runs", {}) or {}).values()
        if getattr(run, "source", "") in {"user_input", WAKE_SOURCE}
    ]
    positions = _turn_positions(items)
    if not runs or not positions:
        return items
    ends = [_turn_end(items, end) for end in (*positions[1:], len(items))]
    rounds, changes = _rounds_by_run(session), _run_changes(session, runs)
    inserts: dict[int, list[dict[str, Any]]] = {}
    before = 0
    for run, turn in zip(runs, _turns_of_runs(session, items, positions, runs), strict=True):
        before = before if turn is None else turn
        end = ends[before]
        fields = (
            run_result_fields(run, session, rounds, changes)
            if turn is not None and str(getattr(run, "status", "")) in TERMINAL_RUN_STATUSES else {}
        )
        status = _run_status(run, stopped)
        if status in _UNSUCCESSFUL:
            inserts.setdefault(end, []).append({
                "id": f"{run.run_id}:status",
                "kind": "status",
                "status": status,
                "run_id": run.run_id,
                "text": str(getattr(run, "error", "") or "") if status != "cancelled" else "",
                **_failure_code(run),
                "order": items[end - 1].get("order", 0) if end else 0,
                **fields,
            })
        elif turn is not None and end > 0:
            items[end - 1].update(fields)
    if not inserts:
        return items
    result: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        result.extend(inserts.get(index, ()))
        result.append(item)
    return [*result, *inserts.get(len(items), ())]


def _tool_item(execution: Any, order: int) -> dict[str, Any]:
    call = execution.call
    name, arguments = called_tool(str(call.name), call.arguments)
    if name in _SHELL:
        kind = "shell"
    elif name in FILE_CHANGE_TOOLS:
        kind = "edit"
    else:
        kind = "tool"
    started = getattr(execution, "started_at", None)
    ended = getattr(execution, "ended_at", None)
    duration_ms = None
    if isinstance(started, (int, float)) and isinstance(ended, (int, float)) and ended >= started:
        duration_ms = int((ended - started) * 1000)
    result = execution.result.to_dict() if getattr(execution, "result", None) is not None else None
    return {
        "id": call.id,
        "kind": kind,
        "name": name,
        "call_id": call.id,
        "arguments": arguments,
        "phase": tool_phase(getattr(execution, "status", "")),
        "run_id": getattr(execution, "run_id", ""),
        "duration_ms": duration_ms,
        "result": public_tool_result(result),
        "order": order,
    }


def project_subagents(session: Any) -> list[dict[str, Any]]:
    plane = getattr(session, "control_plane", None)
    tree = getattr(plane, "tree", None)
    if not callable(tree):
        return []
    records = tree(None)
    if not isinstance(records, list):
        return []
    projected = []
    # Every node is a delegation; a direct child of the session has no parent.
    for item in _flatten(records):
        usage = item.get("usage") if isinstance(item.get("usage"), dict) else {}
        projected.append({
            "task_id": item.get("id") or item.get("task_id"),
            "parent_id": item.get("parent_id"),
            "tool_call_id": item.get("tool_call_id") or "",
            "depth": item.get("depth") or 1,
            "status": item.get("status"),
            "task": item.get("task"),
            "title": item.get("title") or "",
            "started_at": item.get("started_at"),
            "ended_at": item.get("ended_at"),
            "steps_used": item.get("steps_used") or 0,
            "agent": item.get("agent") or "",
            "step_budget": item.get("step_budget") or 0,
            "total_tokens": usage.get("total_tokens"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "cache_read_tokens": usage.get("cache_read_tokens"),
            "cost_usd": usage.get("cost_usd"),
            "error": str(item.get("error") or "")[:500],
            # Only for a common failure, which interfaces explain in their language.
            **({"error_code": item["error_code"], "error_params": item["error_params"]} if item.get("error_code") else {}),
            "result": result_preview(str(item.get("result") or "")),
            "rounds": item.get("rounds") or 1,
            "worktree": item.get("worktree") or "",
            "changed_files": item.get("changed_files") or [],
        })
    return projected


def project_subagent_timeline(session: Any, task_id: str) -> dict[str, Any] | None:
    """What one delegation did, laid out like the session's own timeline.

    A child still running is read from a copy of its live session; a finished one
    from the records kept when it ended. None when the delegation keeps none.
    """
    plane = getattr(session, "control_plane", None)
    read = getattr(plane, "transcript", None)
    source = read(task_id) if callable(read) else None
    if source is None:
        return None
    copy = source if isinstance(source, DelegatedTranscript) else DelegatedTranscript.of(source)
    requests = [
        str(turn.parsed["request_id"]) for turn in copy.turns
        if isinstance(getattr(turn, "parsed", None), dict) and turn.parsed.get("request_id")
    ]
    items = project_timeline(copy)
    for item in items:
        if item.get("role") == "user":
            item["text"] = without_worktree_note(item["text"])
    return {"task_id": task_id, "items": items, "requests": requests}


def _flatten(nodes: list[Any]) -> list[dict[str, Any]]:
    flat: list[dict[str, Any]] = []
    for item in nodes:
        if not isinstance(item, dict):
            continue
        flat.append(item)
        children = item.get("children")
        if isinstance(children, list) and children and isinstance(children[0], dict):
            flat.extend(_flatten(children))
    return flat


def project_accessed_files(session: Any) -> list[dict[str, Any]]:
    executions = getattr(session, "tool_executions", {}) or {}
    found: dict[str, dict[str, Any]] = {}
    for execution in executions.values():
        call = getattr(execution, "call", None)
        if call is None:
            continue
        name, arguments = called_tool(str(call.name), getattr(call, "arguments", None) or {})
        paths = _paths(arguments)
        # Incomplete or failed tools have not successfully touched workspace files.
        if tool_phase(getattr(execution, "status", "")) != "succeeded":
            continue
        access = (
            "write" if name in FILE_CHANGE_TOOLS
            else "read" if name in {"read", "grep", "code_lookup"}
            else "list" if name in _LIST
            else "touch"
        )
        for path in paths:
            # Re-accessing a path moves it to the end, so the list runs oldest to newest by last access.
            previous = found.pop(path, None)
            wrote = access == "write" or (previous is not None and previous["access"] == "write")
            # Per-tool counts, in first-use order, so clients can show every kind of access.
            tools = dict(previous["tools"]) if previous else {}
            tools[name] = tools.get(name, 0) + 1
            # The latest call per tool, most recent last, so a client can jump to the edit rather than a later read.
            last_calls = dict(previous["last_calls"]) if previous else {}
            last_calls.pop(name, None)
            last_calls[name] = call.id
            # Every call per tool, oldest first, so a client can step back through them.
            calls = {tool: list(ids) for tool, ids in (previous["calls"] if previous else {}).items()}
            calls.setdefault(name, []).append(call.id)
            found[path] = {
                "path": path,
                "access": "write" if wrote else access,
                "tool": name,
                "call_id": call.id,
                "count": (previous["count"] if previous else 0) + 1,
                "tools": tools,
                "last_calls": last_calls,
                "calls": calls,
            }
    return list(found.values())


def _paths(arguments: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in ("file", "path", "target", "directory"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            values.append(value)
    many = arguments.get("paths")
    if isinstance(many, list):
        values.extend(str(item) for item in many if isinstance(item, str) and item)
    return values


def _text(message: dict[str, Any]) -> str:
    content = message.get("content", "")
    return content.strip() if isinstance(content, str) else ""


__all__ = ["last_turn_changes", "last_turn_patch", "project_accessed_files", "project_subagent_timeline", "project_subagents", "project_timeline", "run_result_fields"]


def turn_request_ids(session: Any, ordinal: int) -> list[str]:
    """Logged model requests of the ``ordinal``-th user turn, in order.

    Turns are counted the way the timeline shows them: by the person's own
    messages, not counting ones sent while a turn ran.
    """
    records = getattr(session, "message_records", None) or []
    starts = [
        index for index, record in enumerate(records)
        if (getattr(record, "message", {}) or {}).get("role") == "user"
        and getattr(record, "source", "") in USER_AUTHORED_SOURCES
        and getattr(record, "source", "") != USER_INTERJECTION_SOURCE
    ]
    if not 0 <= ordinal < len(starts):
        return []
    begin = starts[ordinal]
    end = starts[ordinal + 1] if ordinal + 1 < len(starts) else len(records)
    position = {getattr(record, "id", None): index for index, record in enumerate(records)}
    ids: list[str] = []
    for turn in getattr(session, "turns", None) or []:
        parsed = getattr(turn, "parsed", None)
        request_id = parsed.get("request_id") if isinstance(parsed, dict) else None
        index = position.get(getattr(turn, "message_id", None))
        if request_id and index is not None and begin < index < end:
            ids.append(str(request_id))
    return ids


def turn_message_ids(session: Any, start: int | None = None) -> list[dict[str, str]]:
    """Ids of the messages of the turn that began at ``start``, else of the person's last one, as the timeline shows them.

    The browser draws a running turn with temporary ids; when the turn ends it
    swaps in these, in order, so actions on saved messages work at once.
    """
    records = getattr(session, "message_records", None) or []
    if start is None:
        start = int(getattr(session, "active_turn_start_message_index", 0) or 0)
    ids: list[dict[str, str]] = []
    for record in records[start:]:
        if getattr(record, "source", "") == MAIN_CONVERSATION_SOURCE:
            continue
        message = getattr(record, "message", {}) or {}
        role = message.get("role")
        if role == "user" and getattr(record, "source", "") in USER_AUTHORED_SOURCES:
            ids.append({"id": str(record.id), "role": "user"})
        elif role == "assistant" and _text(message):
            ids.append({"id": str(record.id), "role": "assistant"})
    return ids
