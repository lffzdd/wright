"""The tools for durable schedules and their runs. Scheduling code itself says job and run."""

from __future__ import annotations

from typing import Any

from ....domain.model.scheduling import HERE_DAYS, same_plan
from ....domain.model.tool import ToolAccess, ToolResult
from ....domain.model.tool_definition import Tool
from ....domain.model.tool_runtime import ToolRuntime
from .convert import (
    TOOL_FAILURES,
    TRIGGER_SCHEMA,
    parse_trigger,
    run_failure,
    run_view,
    schedule_view,
    scheduling,
)

_SCHEDULES = 100
_RUNS = 20
_CHANGEABLE = ("action", "name", "prompt", "recovery_policy", "max_retries", "retry_delay_seconds")

# People otherwise expect it to run like a system service.
_WHEN_IT_RUNS = {
    "new": "It runs only while a Wright is open in this project: a terminal session, the Web console, or "
    "`wright --ui headless`, which needs no browser. A run that came due before starts once when one opens. "
    "Tell the user what you set up, that it works in a new conversation each time, and this.",
    "here": "It goes on in this conversation while that is open, and after a turn that is still going. What came due "
    f"while it was closed is made up for once. What repeats ends after {HERE_DAYS} days. Tell the user what you set up and this.",
    "notify": "Shown in the Web console and the desktop app whatever is open there, on a phone that was paired, and in a "
    "terminal session of this project. If no Wright is running then, it comes when one is opened. "
    "Tell the user the time you set and this in one sentence.",
}


def create_schedule(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    try:
        jobs = scheduling(runtime)
        action, prompt, trigger = str(arguments["action"]), str(arguments["prompt"]), parse_trigger(arguments)
        for known in jobs.list_jobs(status="active", limit=_SCHEDULES).records:
            if same_plan(known, action, prompt, trigger):
                return ToolResult.success({**schedule_view(known), "note": "This schedule was there already. Nothing was added."})
        record = jobs.create_job(
            name=str(arguments.get("name") or "").strip() or prompt.strip()[:80],
            prompt=prompt,
            trigger=trigger,
            action=action,
            recovery_policy=arguments.get("recovery_policy", "manual"),
            max_retries=int(arguments.get("max_retries", 0)),
            retry_delay_seconds=float(arguments.get("retry_delay_seconds", 30)),
            run_config=arguments.get("run_config"),
        )
        return ToolResult.success({**schedule_view(record), "note": _WHEN_IT_RUNS[record.action]})
    except TOOL_FAILURES as exc:
        return ToolResult.fail(str(exc))


def update_schedule(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    schedule_id = str(arguments["schedule_id"])
    changes = {key: arguments[key] for key in _CHANGEABLE if key in arguments}
    paused = arguments.get("paused")
    if not changes and paused is None and "trigger" not in arguments:
        return ToolResult.fail(f"Nothing to change. Pass at least one of paused, trigger, {', '.join(_CHANGEABLE)}.")
    try:
        jobs = scheduling(runtime)
        changed = False
        if "trigger" in arguments:
            changes["trigger"] = parse_trigger(arguments)
        if changes:
            changed = jobs.update_job(schedule_id, **changes).changed
        if paused is not None:
            changed = (jobs.pause_job if paused else jobs.resume_job)(schedule_id).changed or changed
        return ToolResult.success({**schedule_view(jobs.get_job(schedule_id)), "changed": changed})
    except TOOL_FAILURES as exc:
        return ToolResult.fail(str(exc))


def list_schedules(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    """The schedules; with ``schedule_id`` that one and its runs; with ``run_id`` that run."""
    run_id = str(arguments.get("run_id") or "")
    if run_id:
        try:
            return ToolResult.success(run_view(scheduling(runtime).get_run(run_id)))
        except TOOL_FAILURES as exc:
            return run_failure(exc, run_id=run_id)
    schedule_id = str(arguments.get("schedule_id") or "")
    cursor = arguments.get("cursor")
    try:
        if schedule_id:
            record = scheduling(runtime).get_job(schedule_id)
            page = scheduling(runtime).list_runs(schedule_id, limit=_RUNS, cursor=cursor)
            data = {**schedule_view(record), "runs": [run_view(run, summary=True) for run in page.records]}
        else:
            page = scheduling(runtime).list_jobs(status=arguments.get("status"), limit=_SCHEDULES, cursor=cursor)
            data = {
                "count": len(page.records),
                "schedules": [schedule_view(record, summary=True) for record in page.records],
            }
    except TOOL_FAILURES as exc:
        return ToolResult.fail(str(exc))
    return ToolResult.success({**data, "next_cursor": page.next_cursor})


def cancel_schedule(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    schedule_id, run_id = str(arguments.get("schedule_id") or ""), str(arguments.get("run_id") or "")
    if bool(schedule_id) == bool(run_id):
        return ToolResult.fail("Pass schedule_id to end a schedule, or run_id to stop only that run.")
    reason = str(arguments.get("reason") or "cancelled by root Agent")[:1_000]
    if run_id:
        return _cancel_run(run_id, reason, runtime)
    try:
        change = scheduling(runtime).cancel_job(schedule_id, reason)
        return ToolResult.success({**schedule_view(change.job), "changed": change.changed})
    except TOOL_FAILURES as exc:
        return ToolResult.fail(str(exc))


def _cancel_run(run_id: str, reason: str, runtime: ToolRuntime) -> ToolResult:
    try:
        result, schedule_status = scheduling(runtime).cancel_run(run_id, reason)
    except TOOL_FAILURES as exc:
        return run_failure(exc, run_id=run_id)
    return ToolResult.success({
        **run_view(result.run),
        "already_terminal": not result.changed and result.run.terminal,
        "changed": result.changed,
        "schedule_status": schedule_status,
        "message": "Only this run was affected. The schedule goes on as before.",
    })


def _describe_persistent_mutation(arguments: dict[str, Any]) -> ToolAccess:
    return ToolAccess(
        frozenset({"persistent_write"}),
        subject=str(arguments.get("schedule_id") or arguments.get("run_id") or arguments.get("name") or ""),
        risk_flags=("persistent_automation",),
        reason="change a durable automation that can wake the Agent later",
    )


def _describe_creation(arguments: dict[str, Any]) -> ToolAccess:
    """Only work outside every conversation needs a word of the person: nobody watches it, and it runs by itself.

    A reminder does nothing but show its text, and in the conversation each step is judged as any other.
    """
    if arguments.get("action") in {"notify", "here"}:
        return _within_the_session(arguments, "plan a reminder or a later turn of this conversation")
    return _describe_persistent_mutation(arguments)


def _describe_end(arguments: dict[str, Any]) -> ToolAccess:
    return _within_the_session(arguments, "stop a schedule or one of its runs")


def _describe_update(arguments: dict[str, Any]) -> ToolAccess:
    if arguments.get("paused") is True and set(arguments) <= {"schedule_id", "paused"}:
        return _within_the_session(arguments, "pause a schedule")
    return _describe_persistent_mutation(arguments)


def _within_the_session(arguments: dict[str, Any], reason: str) -> ToolAccess:
    return ToolAccess(
        frozenset({"execution_control"}),
        subject=str(arguments.get("schedule_id") or arguments.get("run_id") or arguments.get("prompt") or "")[:200],
        risk_flags=("controls_live_execution",),
        reason=reason,
    )


def _describe_schedule_read(arguments: dict[str, Any]) -> ToolAccess:
    return ToolAccess(
        frozenset({"internal_read"}),
        subject=str(arguments.get("run_id") or arguments.get("schedule_id") or ""),
        reason="read durable automation state",
    )


_SCHEDULE_ID = {"type": "string", "minLength": 1}
_RUN_ID = {"type": "string", "minLength": 1, "description": "One run of a schedule, as list_schedules names it"}
_DEFINITION = {
    "action": {
        "type": "string", "enum": ["notify", "here", "new"],
        "description": (
            "What happens when it is due. notify: only show the user the text, no work is done and no tokens are "
            "used; for \"remind me to push at 3\". here: go on in this conversation, which needs what was said "
            "in it; for \"look every 10 minutes whether that test is done\" or \"leave it, go on with this in two hours\". new: work in a new conversation "
            "that knows nothing of this one; for \"check the docs every morning\". "
            "When the work can stand alone or you are unsure, use new: here carries the whole conversation each time."
        ),
    },
    "name": {"type": "string", "minLength": 1, "maxLength": 200, "description": "A short label, in the user's language"},
    "prompt": {
        "type": "string", "minLength": 1, "maxLength": 4_000,
        "description": "notify: the text the user is shown, without the time. here, new: what to do. "
        "For new, include everything it needs.",
    },
    "trigger": TRIGGER_SCHEMA,
    "recovery_policy": {
        "type": "string", "enum": ["manual", "retry"],
        "description": "retry: a run that failed before it used any tool is tried again, max_retries times",
    },
    "max_retries": {"type": "integer", "minimum": 0, "maximum": 20},
    "retry_delay_seconds": {"type": "number", "minimum": 0, "maximum": 86_400},
}


create_schedule_tool = Tool(
    name="create_schedule",
    description=(
        "Remind the user, or do something later, again and again or whenever something changes. action says what happens when it is due. "
        "Trigger types: once (delay_seconds for \"in 20 minutes\", run_at for a date, or cron for a time or a weekday such as "
        "\"on Thursday at 2\": still type once), "
        "interval, cron for repeated times of day or weekdays, file_change inside workspace, web_change for a public HTTP(S) "
        "page, or named external event."
    ),
    parameters={
        "type": "object",
        "properties": {
            **_DEFINITION,
            "run_config": {
                "type": "object",
                "description": "For these runs only; it cannot grant extra permissions.",
                "properties": {
                    "model": {"type": "string", "minLength": 1, "maxLength": 200},
                    "max_steps": {"type": "integer", "minimum": 1, "maximum": 1000},
                },
                "additionalProperties": False,
            },
        },
        "required": ["action", "prompt", "trigger"],
        "additionalProperties": False,
    },
    call=create_schedule,
    required_capabilities=frozenset({"scheduling"}),
    access_descriptor=_describe_creation,
    defer_to_model=True,
)


update_schedule_tool = Tool(
    name="update_schedule",
    description=(
        "Change a schedule or reminder in place, or pause and resume it. What you leave out stays as it is. "
        "Runs already queued or going are not affected."
    ),
    parameters={
        "type": "object",
        "properties": {
            "schedule_id": _SCHEDULE_ID,
            "paused": {"type": "boolean", "description": "true stops new runs, false lets them start again"},
            **_DEFINITION,
        },
        "required": ["schedule_id"],
        "additionalProperties": False,
    },
    call=update_schedule,
    required_capabilities=frozenset({"scheduling"}),
    access_descriptor=_describe_update,
    defer_to_model=True,
)


list_schedules_tool = Tool(
    name="list_schedules",
    description=(
        "List the schedules and reminders of the project. With schedule_id, read that schedule and its latest runs; "
        "with run_id, read that run and its result. outcome=unconfirmed is not a successful completion."
    ),
    parameters={
        "type": "object",
        "properties": {
            "schedule_id": _SCHEDULE_ID,
            "run_id": _RUN_ID,
            "status": {"type": "string", "enum": ["active", "paused", "completed", "cancelled"]},
            "cursor": {"type": "string", "description": "next_cursor of the page before"},
        },
        "required": [],
        "additionalProperties": False,
    },
    call=list_schedules,
    required_capabilities=frozenset({"scheduling"}),
    access_descriptor=_describe_schedule_read,
    is_concurrency_safe=lambda args: True,
    defer_to_model=True,
)


cancel_schedule_tool = Tool(
    name="cancel_schedule",
    description=(
        "With schedule_id, end a schedule or reminder and ask its active runs to stop. "
        "With run_id, stop only that run; the schedule goes on."
    ),
    parameters={
        "type": "object",
        "properties": {
            "schedule_id": _SCHEDULE_ID,
            "run_id": _RUN_ID,
            "reason": {"type": "string", "maxLength": 1_000},
        },
        "required": [],
        "additionalProperties": False,
    },
    call=cancel_schedule,
    required_capabilities=frozenset({"scheduling"}),
    access_descriptor=_describe_end,
    defer_to_model=True,
)
