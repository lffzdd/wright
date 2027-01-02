"""Shared session event dispatch for the CLI REPL and the fullscreen TUI.

Hosts stay separate (Repl vs Textual App). This module is only the queue
consumer: USER_INPUT, background tasks, loops, durable runs, slash commands.
"""

from __future__ import annotations

import json
import os
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ...common.errors import coded, error_display
from ...core.logger import get_logger
from ...domain.gateway.scheduling import JobRunLedger, SchedulingError
from ...domain.model.attachment import MAX_ATTACHMENTS_PER_TURN, AttachmentError
from ...domain.model.command import STOPPED_BY_USER
from ...domain.model.scheduling import JobDefinition
from ...domain.model.session.block_marks import block_mark
from ...domain.model.session.goal import GoalError, parse_goal_command
from ...domain.model.session.quotes import with_quotes
from ...domain.model.session.side import is_side_session
from ...domain.model.session.trial import is_check_session
from ...domain.model.session.user_command import typed_command
from ..composition.job_runner import launch_job_run, run_leaves_files_alone
from ..composition.runtime import WrightRuntime
from ..composition.settings import settings_service
from ..execution.directory import (
    DirectoryWaitCancelled,
    bind_directory_work,
    reset_directory_work,
    wait_fields,
)
from ..session_runtime.attachments import public_attachment
from ..session_runtime.events import session_status
from ..session_runtime.loops import (
    SessionLoops,
    parse_loop_command,
    short_interval,
)
from ..session_runtime.wake import wake_fields
from ..settings.command import USAGE as SETTINGS_USAGE
from ..settings.command import run_settings_command, settings_rows
from ..workspace.mentions import capture_turn
from ..workspace.modes import plan_ready
from ..workspace.timeline import run_result_fields, turn_message_ids
from .goals import (
    after_turn,
    clear_goal,
    goal_event,
    goal_heard,
    pause_goal,
    resume_goal,
    set_goal,
)
from .history_projection import current_run_id, latest_turn_history_id
from .notices import completion_notice, end_already_read
from .user_command import run_user_command

logger = get_logger(__name__)

SlashHandler = Callable[[str, WrightRuntime], None]


@dataclass(frozen=True)
class SlashCommand:
    """A command's shared execution and presentation contract."""

    name: str
    description: str
    usage: str
    handler: SlashHandler | None = None


def _notice(rt: WrightRuntime, text: str, *, code: str = "", **params: object) -> None:
    rt.event_renderer.on_system_notice(
        text,
        code=code,
        params={key: "" if value is None else str(value) for key, value in params.items()},
    )


def _publish_execution(rt: WrightRuntime, execution: str, reason: str = "") -> None:
    rt.publisher.publish(
        "session.status_changed",
        session_status(
            rt.session_state.session_id, lifecycle="open", execution=execution,
            **wait_fields(reason),
        ),
    )


def _render_job_run_finished(store: JobRunLedger, run_id: str, rt: WrightRuntime) -> None:
    """只打一行摘要，不注入 root 上下文、不跑 Agent turn。"""
    try:
        run = store.get_run(run_id)
    except SchedulingError:
        _notice(rt, f"durable run {run_id} finished", code="notice.job_ended", name=run_id, detail="")
        return
    preview = (run.result or run.error or "").replace("\n", " ").strip()
    if len(preview) > 120:
        preview = preview[:117] + "..."
    detail = f": {preview}" if preview else ""
    _notice(
        rt,
        f"schedule run {run.job_name} [{run.status}] run_id={run.id}{detail}",
        code=f"notice.job_{run.status}" if run.status in {"completed", "failed", "cancelled"} else "notice.job_ended",
        name=run.job_name, detail=detail,
    )


def _parse_external_event_command(value: str) -> tuple[str, dict]:
    parts = value.strip().split(maxsplit=2)
    if len(parts) < 2:
        raise coded(ValueError("Usage: /event <name> [JSON object]"), "notice.event_usage")
    payload: dict = {}
    if len(parts) == 3:
        try:
            parsed = json.loads(parts[2])
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            raise coded(ValueError("event payload must be a JSON object"), "notice.event_payload")
        payload = parsed
    return parts[1], payload


def describe_when(job: JobDefinition) -> str:
    """When it is due, the way one would type it."""
    trigger = job.trigger
    if trigger.every_seconds:
        return short_interval(trigger.every_seconds)
    if trigger.run_at is not None:
        return f"{datetime.fromtimestamp(trigger.run_at):%Y-%m-%d %H:%M}"
    return trigger.cron or trigger.path or trigger.event_name


def _handle_loop_command(value: str, registry: SessionLoops, rt: WrightRuntime) -> None:
    action, payload = parse_loop_command(value)
    if action == "list":
        records = registry.list_loops()
        if not records:
            _notice(rt, "No loop is running", code="notice.no_loops")
            return
        for record in records:
            every = describe_when(record)
            count = registry.times_run(record.id)
            _notice(
                rt,
                f"  {record.id}  every {every}  tick={count}  {record.name}",
                code="notice.loop_row", loop_id=record.id, interval=every, count=count, name=record.name,
            )
        return
    if action == "stop":
        record = registry.stop(str(payload))
        _notice(
            rt,
            f"Stopped loop {record.id} ({record.name})",
            code="notice.loop_stopped",
            loop_id=record.id,
            name=record.name,
        )
        return
    interval, prompt = payload
    record = registry.create(prompt=prompt, interval_seconds=interval)
    every = describe_when(record)
    _notice(
        rt,
        f"loop {record.id} every {every}: {record.prompt}",
        code="notice.loop_created", loop_id=record.id, interval=every, prompt=record.prompt,
    )


def _cmd_history(text: str, rt: WrightRuntime) -> None:
    arg = text.strip()[len("/history"):].strip().lower()
    payload: dict[str, object] = {}
    if arg == "all":
        payload = {"pager": True}
    elif arg.isdigit():
        payload = {"max_turns": int(arg)}
    elif arg:
        _notice(rt, "Usage: /history [N|all]", code="notice.history_usage")
        return
    rt.publisher.publish("session.history_requested", payload)


def _cmd_help(_text: str, rt: WrightRuntime) -> None:
    lines = ["Commands:"]
    for command in SLASH_COMMANDS.values():
        lines.append(f"  {command.usage:<24} {command.description}")
    commands = "\n".join(lines[1:])
    _notice(rt, "\n".join(lines), code="notice.help", commands=commands)


def _cmd_status(_text: str, rt: WrightRuntime) -> None:
    session = rt.session_state
    usage = session.task_usage()
    _notice(
        rt,
        "\n".join((
            f"session  {session.session_id}  ({getattr(session, 'lifecycle', 'open')})",
            f"workspace  {session.workspace_dir}",
            (
                f"task usage  {usage.prompt_tokens:,} in  ·  "
                f"{usage.completion_tokens:,} out  ·  {usage.total_tokens:,} total"
            ),
        )),
        code="notice.status", session=session.session_id, directory=session.workspace_dir,
        sent=usage.prompt_tokens, received=usage.completion_tokens, total=usage.total_tokens,
    )


def _cmd_compact(text: str, rt: WrightRuntime) -> None:
    parts = text.strip().split(maxsplit=1)
    instructions = parts[1] if len(parts) > 1 else ""
    _notice(rt, "Compacting the conversation…", code="notice.compacting")
    result = rt.agent.compact(instructions)
    count = result["summarized_messages"]
    summary = result.get("summary")
    payload: dict[str, object] = {
        "text": f"Conversation compacted: {count} messages summarized. Later requests start from the summary.",
        "code": "notice.compacted",
        "params": {"count": str(count)},
    }
    if isinstance(summary, str) and summary:
        payload["compaction"] = {"id": str(result.get("record_id") or ""), "text": summary}
    rt.publisher.publish("system.notice", payload)


def _cmd_event(text: str, rt: WrightRuntime) -> None:
    event_name, event_payload = _parse_external_event_command(text)
    scheduler = rt.services.job_scheduler
    if scheduler is None:
        raise coded(RuntimeError("autonomy scheduler is not configured"), "notice.command_unavailable", command="/event")
    event_id = scheduler.emit_event(event_name, event_payload)
    _notice(rt, f"external event accepted (id={event_id})", code="notice.event_sent", name=event_name)


def _cmd_settings(text: str, rt: WrightRuntime) -> None:
    service = settings_service(rt.project_context.project_root)
    words = text.split()[1:]
    if words not in ([], ["all"]):
        said, code, params = run_settings_command(text, service)
        _notice(rt, said, code=code, **params)
        return
    view = service.describe()
    rows, paths = settings_rows(view, every=bool(words)), view["paths"]
    _notice(
        rt, f"Settings (new sessions use these; environment variables override the files)\n{rows}",
        code="notice.settings.all" if words else "notice.settings" if rows else "notice.settings.none",
        rows=rows, user=paths["user"], project=paths["project"] or "-",
    )


def _cmd_loop(text: str, rt: WrightRuntime) -> None:
    registry = rt.services.loop_registry
    if registry is None:
        raise coded(RuntimeError("in-session loop runtime is not configured"), "notice.command_unavailable", command="/loop")
    _handle_loop_command(text, registry, rt)


GOAL_USAGE = "/goal [--turns N] [--tokens N] <goal>|pause|resume|clear"

SLASH_COMMANDS: dict[str, SlashCommand] = {
    "/help": SlashCommand("/help", "show available commands", "/help", _cmd_help),
    "/status": SlashCommand("/status", "show session and task usage", "/status", _cmd_status),
    "/history": SlashCommand("/history", "show prior turns", "/history [all|N]", _cmd_history),
    "/compact": SlashCommand(
        "/compact", "summarize the conversation so far", "/compact [instructions]", _cmd_compact,
    ),
    "/loop": SlashCommand("/loop", "create, list, or stop a loop", "/loop <interval|list|stop>", _cmd_loop),
    "/goal": SlashCommand("/goal", "work until a goal is reached", GOAL_USAGE),
    "/event": SlashCommand("/event", "emit an external event", "/event <name> [JSON]", _cmd_event),
    "/settings": SlashCommand("/settings", "show or change runtime settings", SETTINGS_USAGE, _cmd_settings),
    "/attach": SlashCommand("/attach", "attach one or more images", "/attach PATH..."),
    "/attachments": SlashCommand("/attachments", "list pending images", "/attachments"),
    "/detach": SlashCommand("/detach", "remove a pending image", "/detach INDEX|all"),
    "/send": SlashCommand("/send", "send pending images", "/send [prompt]"),
}


def slash_command_matches(
    text: str,
    extra_commands: tuple[SlashCommand, ...] = (),
) -> tuple[SlashCommand, ...]:
    """Return commands matching a slash-command prefix, in display order."""
    if not text.startswith("/") or any(char.isspace() for char in text):
        return ()
    prefix = text.lower()
    # An interface may describe a shared command in its own words; list it once.
    commands = {**SLASH_COMMANDS, **{command.name: command for command in extra_commands}}
    return tuple(command for command in commands.values() if command.name.startswith(prefix))


def _refuse(rt: WrightRuntime, command: str, error: Exception) -> None:
    """Say why a typed command did nothing."""
    code, params = error_display(error)
    if not code:
        code, params = "notice.command_failed", {"command": command, "reason": str(error)}
    _notice(rt, f"{command} rejected: {error}", code=code, **params)


def dispatch_slash(text: str, rt: WrightRuntime) -> bool:
    """Handle a slash command. Returns True if `text` was a known command."""
    stripped = text.strip()
    if not stripped:
        return False
    head = stripped.split(maxsplit=1)[0].lower()
    command = SLASH_COMMANDS.get(head)
    if command is None:
        return False
    try:
        if command.handler is None:
            return False
        command.handler(text, rt)
    except Exception as exc:
        _refuse(rt, head, exc)
    return True


def _attachment_notice(rt: WrightRuntime) -> tuple[str, str, dict[str, str]]:
    drafts = getattr(rt, "draft_attachments", None)
    if drafts is None:
        text = "This runtime does not support attachments"
        return text, "notice.attachments_unsupported", {}
    records = drafts.summaries()
    if not records:
        text = "No images are waiting to be sent"
        return text, "notice.no_pending_images", {}
    listing = "\n".join(
        f"  [{index}] {record.filename} ({record.width}×{record.height})"
        for index, record in enumerate(records, 1)
    )
    return f"Images waiting to be sent:\n{listing}", "notice.pending_images", {"listing": listing}


def _dispatch_attachment_command(text: str, rt: WrightRuntime) -> tuple[bool, str | None]:
    """Return (handled, prompt-to-send); attachment drafts are host-local."""
    stripped = text.strip()
    head, _, tail = stripped.partition(" ")
    drafts = getattr(rt, "draft_attachments", None)
    if head == "/attach":
        if drafts is None:
            _notice(rt, "This runtime does not support attachments", code="notice.attachments_unsupported")
            return True, None
        try:
            added = drafts.attach_paths([item[1:-1] if len(item) >= 2 and item[0] == item[-1] and item[0] in "\"'" else item for item in shlex.split(tail, posix=os.name != "nt")])
            names = ", ".join(record.filename for record in added)
            _notice(rt, f"Attached: {names}", code="notice.attached", names=names)
        except (AttachmentError, OSError, ValueError) as exc:
            _refuse(rt, head, exc)
        return True, None
    if head == "/attachments":
        text, code, params = _attachment_notice(rt)
        _notice(rt, text, code=code, **params)
        return True, None
    if head == "/detach":
        if drafts is None:
            _notice(rt, "This runtime does not support attachments", code="notice.attachments_unsupported")
            return True, None
        try:
            removed = drafts.detach(tail.strip())
            names = ", ".join(record.filename for record in removed)
            _notice(rt, f"Removed: {names}", code="notice.removed", names=names)
        except AttachmentError as exc:
            _refuse(rt, head, exc)
        return True, None
    if head == "/send":
        return False, tail.strip()
    return False, None


def _dispatch_goal_command(text: str, rt: WrightRuntime) -> tuple[bool, str | None]:
    """Return (handled, message-to-send): setting a goal starts its first turn."""
    if text.strip().partition(" ")[0].lower() != "/goal":
        return False, None
    try:
        action, given = parse_goal_command(text)
        if action == "set":
            set_goal(rt, **given)
            return False, given["objective"]
        # A change is told by the event of its own; only one that did nothing needs a word.
        if action == "clear" and clear_goal(rt) is None:
            _notice(rt, "No goal is set", code="notice.goal.none")
        elif action == "pause" and not pause_goal(rt):
            _notice(rt, "No goal is being worked on", code="notice.goal.not_going")
        elif action == "resume" and not resume_goal(rt):
            _notice(rt, "There is no goal to go on with", code="notice.goal.nothing_to_resume")
        elif action == "show":
            _show_goal(rt)
    except GoalError as exc:
        _refuse(rt, "/goal", exc)
    return True, None


def _show_goal(rt: WrightRuntime) -> None:
    goal = rt.session_state.goal
    if goal is None:
        _notice(rt, "No goal is set. /goal WHAT sets one.", code="notice.goal.none")
        return
    _notice(
        rt, f"Goal [{goal.status}]: {goal.objective}\n{goal.turns} turns, {goal.tokens:,} tokens. {goal.reason}".strip(),
        code="notice.goal.shown", objective=goal.objective, turns=goal.turns, tokens=f"{goal.tokens:,}",
        reason=goal.reason,
    )


def _failure_text(failure: Exception) -> str:
    return f"{type(failure).__name__}: {failure}"


def _failure_code(code: str, params: dict[str, str]) -> dict[str, object]:
    """The stable code of a common failure, as every other notice carries it."""
    return {"code": code, "params": dict(params)} if code else {}


def _publish_turn_terminal(
    rt: WrightRuntime,
    command_id: str,
    started_turn_id: str,
    failure: Exception | None = None,
    *,
    first_message: int | None = None,
) -> None:
    """Publish the terminal event after the session record exists.

    The history id is the turn or run that this event makes visible. It is
    recorded by the publisher in the same lock as the sequence number.
    """

    session = rt.session_state
    run_id = current_run_id(session)
    identity = latest_turn_history_id(session, run_id) or run_id or started_turn_id
    payload: dict[str, object] = {"command_id": command_id, "run_id": run_id}
    run = session.current_run()
    if run is not None:
        payload.update(run_result_fields(run, session))
    payload["message_ids"] = turn_message_ids(session, first_message)
    if failure is not None:
        payload["error"] = _failure_text(failure)
        payload.update(_failure_code(*error_display(failure)))
        rt.publisher.publish("turn.failed", payload, turn_id=identity)
        return
    if session.current_run_status() == "interrupted":
        # Wright is closing. Whoever goes on with the session elsewhere should not read that someone stopped it.
        payload.update(
            status="interrupted", error="Wright stopped before this run finished",
            code="error.session_owner_stopped", params={},
        )
        rt.publisher.publish("turn.failed", payload, turn_id=identity)
    elif rt.cancellation_event.is_set():
        rt.publisher.publish("turn.cancelled", payload, turn_id=identity)
    elif session.current_run_status() == "completed":
        payload["plan_ready"] = plan_ready(session)
        rt.publisher.publish("turn.completed", payload, turn_id=identity)
    else:
        payload["status"] = session.current_run_status()
        run = session.current_run()
        detail = getattr(run, "error", "") if run is not None else ""
        if detail:
            payload["error"] = detail
            payload.update(_failure_code(run.error_code, run.error_params))
        rt.publisher.publish("turn.failed", payload, turn_id=identity)


def _goes_beside(rt: WrightRuntime, claim: Callable[[], bool]) -> bool:
    """Whether the agent cannot change files with what it is put together from now.

    ``claim`` gets the directory should the user add what can, while the turn runs.
    """
    tools = getattr(rt, "session_tools", None)
    if tools is None:
        return False
    try:
        rt.agent.refresh_tools()
        return tools.go_beside(claim)
    except Exception:  # the turn meets it again and reports it
        logger.warning("could not tell whether a turn needs its directory", exc_info=True)
        return False


def _run_turn(
    rt: WrightRuntime,
    work: Callable[[], object],
    opening: dict[str, object],
    *,
    command_id: str = "",
) -> None:
    """Run one turn of the root agent, whether a person or an event started it.

    It holds the directory meanwhile unless it cannot change files, can be stopped, and tells every interface
    when it starts and how it ends. ``opening`` says what started it.
    """
    session_state = rt.session_state
    rt.agent_idle.clear()
    unprepared: Exception | None = None
    if (before_turn := getattr(rt, "before_turn", None)) is not None:
        try:
            before_turn()
        except Exception as exc:  # reported below, as a turn that failed
            unprepared = exc
    first_message = len(session_state.message_records)
    turn_id = f"{session_state.session_id}:{first_message}"
    # Such work runs at the same time as whatever has the directory.
    session_id = session_state.session_id
    coordinator = getattr(rt, "directory_coordinator", None)
    lease = None
    token = None

    def claim() -> bool:
        nonlocal lease, token
        if coordinator is None:
            return True
        try:
            lease = coordinator.acquire(
                rt.project_context.execution_root,
                kind="turn",
                holder_id=command_id or turn_id,
                session_id=session_state.session_id,
                label=f"session {session_state.session_id}",
                cancel=rt.cancellation_event,
                on_queued=lambda reason: _publish_execution(rt, "queued", reason),
            )
        except DirectoryWaitCancelled:
            return False
        token = bind_directory_work(coordinator, lease)
        _publish_execution(rt, "running")
        return True

    beside = is_side_session(session_id) or is_check_session(session_id) or _goes_beside(rt, claim)
    if beside:
        _publish_execution(rt, "running")
    elif not claim():
        rt.agent_idle.set()
        _publish_execution(rt, "idle")
        return
    try:
        rt.publisher.publish(
            "turn.started",
            {**opening, "message_index": first_message, "command_id": command_id},
            turn_id=turn_id,
        )
        try:
            if unprepared is not None:
                raise unprepared
            work()
            _publish_turn_terminal(rt, command_id, turn_id, first_message=first_message)
        except Exception as exc:
            # The turn failed before the Agent could record it (for example
            # while preparing the Run). Record and report it, but keep the
            # session alive: one bad turn must not close the conversation.
            logger.warning("turn failed outside the agent loop", exc_info=True)
            if session_state.current_run_status() not in {"completed", "failed", "cancelled", "interrupted", "idle"}:
                session_state.mark_failed(_failure_text(exc), *error_display(exc))
                checkpoint = getattr(rt.agent, "checkpoint", None)
                if callable(checkpoint):
                    checkpoint()
            _publish_turn_terminal(rt, command_id, turn_id, failure=exc, first_message=first_message)
    finally:
        if token is not None:
            reset_directory_work(token)
        if lease is not None:
            lease.release()
        if (tools := getattr(rt, "session_tools", None)) is not None:
            tools.turn_ended()
        # Before the event: a client that reads the session on seeing "idle"
        # would otherwise be told "running", and no later event corrects it.
        rt.agent_idle.set()
        if coordinator is not None or beside:
            _publish_execution(rt, "idle")


def _wake(rt: WrightRuntime, event: dict) -> None:
    """Let the agent go on because of ``event``, in a turn of its own that nobody typed."""
    # A stop meant for an earlier turn must not end this one.
    rt.cancellation_event.clear()
    _run_turn(rt, lambda: rt.agent.run_runtime_event(event), {"prompt": "", "wake": wake_fields(event)})


def _go_on_by_schedule(rt: WrightRuntime, loops: SessionLoops, run_id: str) -> None:
    rt.agent_idle.clear()
    tools = getattr(rt, "session_tools", None)
    try:
        run = loops.begin(run_id)
        if run is None:
            return
        first_message = len(rt.session_state.message_records)
        status, error = "failed", "the turn did not run"
        try:
            if tools is not None:
                tools.nobody_there = True
            _wake(rt, loops.runtime_event(run))
            # Without a message of its own it never got the directory: it was stopped while it waited.
            ended = rt.session_state.current_run_status()
            status = ended if ended in {"completed", "failed"} else "cancelled"
            if len(rt.session_state.message_records) == first_message:
                status = "cancelled"
            error = ""
        finally:
            # Conversation tools are recorded on the turn, not in the durable worker journal.
            turn = rt.session_state.current_run()
            loops.finish(
                run_id, status=status, result=_last_answer(rt, first_message), error=error,
                used_tools=turn is None or bool(turn.tool_execution_ids),
            )
    except Exception:
        logger.exception("a schedule of the conversation failed: %s", run_id)
    finally:
        if tools is not None:
            tools.nobody_there = False
        rt.agent_idle.set()


def _last_answer(rt: WrightRuntime, first_message: int) -> str:
    for record in reversed(rt.session_state.message_records[first_message:]):
        content = record.message.get("content")
        if record.message.get("role") == "assistant" and isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def _tell_later(rt: WrightRuntime, identifier: str) -> None:
    """The agent hears of it with the next message, or it would still count on the task."""
    keep = getattr(getattr(rt.agent, "ended_meanwhile", None), "keep", None)
    if callable(keep):
        keep(identifier)


def _tell_ended(rt: WrightRuntime, task: dict, identifier: str) -> None:
    """Say that background work ended when the agent is not woken for it."""
    _tell_later(rt, identifier)
    ended = {"completed": "ended", "failed": "failed", "cancelled": "stopped"}.get(str(task.get("status")), "ended")
    name = wake_fields({"type": "task_notification", "task": task})["text"] or identifier
    _notice(rt, f"background task {identifier} {ended}: {name}", code=f"notice.background_{ended}", task=name)


def _of_this_request(session, run_id: str) -> bool:
    """Whether a run works on what the person asked last. Being woken starts a new run for the same request."""
    active, run = session.active_run(), session.runs.get(run_id)
    if active is None or run is None:
        return False
    return (run.root_run_id or run.run_id) == (active.root_run_id or active.run_id)


def process_session_event(rt: WrightRuntime, event_type: str, payload: object) -> bool:
    """Consume one event from the session queue, and see whether the session's goal wants another turn.

    Returns True when the host should stop (EXIT).
    """
    stop = _process(rt, event_type, payload)
    if not stop and getattr(rt.session_state, "goal", None) is not None:
        _look_at_goal(rt)
    return stop


def _look_at_goal(rt: WrightRuntime) -> None:
    rt.agent_idle.clear()
    try:
        after_turn(rt)
    finally:
        rt.agent_idle.set()


def _process(rt: WrightRuntime, event_type: str, payload: object) -> bool:
    if event_type == "EXIT":
        return True

    session_state = rt.session_state
    services = rt.services
    agent_idle = rt.agent_idle
    loop_registry = services.loop_registry
    job_scheduler = services.job_scheduler
    background_runtime = services.agent_background

    if event_type == "USER_INPUT":
        agent_idle.clear()
        rt.cancellation_event.clear()
        if isinstance(payload, dict) and payload.get("shell"):
            _publish_execution(rt, "running")
            try:
                run_user_command(rt, typed_command(str(payload["prompt"])), str(payload.get("command_id", "")))
            finally:
                agent_idle.set()
                _publish_execution(rt, "idle")
            return False
        if isinstance(payload, dict):
            user_input = str(payload.get("prompt", ""))
            command_id = str(payload.get("command_id", ""))
            attachment_ids = [
                str(item) for item in payload.get("attachment_ids", [])
                if isinstance(item, str)
            ]
            references = [
                item for item in payload.get("references", [])
                if isinstance(item, dict)
            ]
            quotes = list(payload.get("quotes") or [])
            blocks_added = bool(payload.get("blocks_added"))
        else:
            user_input = str(payload)
            command_id = ""
            attachment_ids = []
            references = []
            quotes = []
            blocks_added = False
        handled, send_prompt = _dispatch_attachment_command(user_input, rt)
        if handled:
            agent_idle.set()
            return False
        if send_prompt is None:
            handled, send_prompt = _dispatch_goal_command(user_input, rt)
            if handled:
                agent_idle.set()
                return False
        if send_prompt is not None:
            user_input = send_prompt
        if dispatch_slash(with_quotes(user_input, quotes), rt):
            agent_idle.set()
            return False
        drafts = getattr(rt, "draft_attachments", None)
        if drafts is not None and len({*drafts.ids, *attachment_ids}) <= MAX_ATTACHMENTS_PER_TURN:
            attachment_ids = list(dict.fromkeys([*drafts.consume(), *attachment_ids]))
        if not user_input.strip() and not attachment_ids and not references and not quotes:
            _notice(
                rt,
                "Type a message, or attach an image with /attach first",
                code="notice.need_input",
            )
            agent_idle.set()
            return False
        captured: list[dict] = []
        if references:
            user_input, captured = capture_turn(rt, user_input, references)
        goal_heard(rt)
        tools = getattr(rt, "session_tools", None)
        mark = block_mark(
            [record.message for record in session_state.message_records], tools.next_blocks(), session_state.work, added=blocks_added,
        ) if tools is not None else None
        _run_turn(
            rt,
            lambda: rt.agent.run(
                user_input,
                cancellation_check=rt.cancellation_event.is_set,
                attachment_ids=attachment_ids,
                **({"quotes": quotes} if quotes else {}),
                **({"blocks": mark} if mark else {}),
            ),
            {
                "prompt": user_input,
                "references": captured,
                **({"quotes": quotes} if quotes else {}),
                **({"blocks": mark} if mark else {}),
                "attachments": [
                    public_attachment(record)
                    for record in session_state.attachment_records(attachment_ids)
                ],
            },
            command_id=command_id,
        )
        return False

    if event_type == "TASK_DONE":
        agent_idle.clear()
        try:
            notice = completion_notice(rt, str(payload))
            if notice is None:
                logger.warning("ignored unknown background completion event: %s", payload)
            else:
                task = notice["task"]
                task_run = task.get("run_id") or ""
                identifier = task.get("command_id") or task.get("agent_task_id") or payload
                if task_run and not _of_this_request(rt.session_state, task_run):
                    _tell_ended(rt, task, str(identifier))
                elif task.get("cancel_reason") == STOPPED_BY_USER:
                    # The person knows; a turn about it would only cost.
                    _tell_later(rt, str(identifier))
                    # Views only read again when something is published.
                    _publish_execution(rt, "idle")
                elif rt.session_state.current_run_status() in {"failed", "cancelled"}:
                    # The turn already failed (a usage limit, a bad key); waking it
                    # would send the same request again. Or the person stopped it, and
                    # it should stay stopped. The next message picks the result up.
                    _tell_ended(rt, task, str(identifier))
                elif end_already_read(rt.session_state, str(identifier)):
                    logger.debug("background task %s was already read by the agent", identifier)
                else:
                    _wake(rt, notice)
        finally:
            agent_idle.set()
        return False

    if event_type == "HOOK_FEEDBACK":
        # Heard already when a request went out since; otherwise it starts a turn of its own.
        state = rt.session_state
        if rt.lifecycle.has_context() and state.active_run_id and state.current_run_status() not in {"failed", "cancelled"}:
            _wake(rt, {"type": "hook_feedback"})
        return False

    if event_type == "DURABLE_RUN_DUE":
        if job_scheduler is None or background_runtime is None or services.durable_store is None:
            logger.error("durable run dispatch missing scheduler/runtime: %s", payload)
            return False
        coordinator = getattr(rt, "directory_coordinator", None)
        lease = None
        tools = getattr(rt, "session_tools", None)
        beside = tools is not None and run_leaves_files_alone(
            services.durable_store, str(payload), tools.every_base_tool, tools.manager,
        )
        if coordinator is not None and not beside:
            try:
                lease = coordinator.acquire(
                    rt.project_context.execution_root,
                    kind="automation",
                    holder_id=str(payload),
                    session_id=session_state.session_id,
                    label=f"automation run {payload}",
                    cancel=rt.cancellation_event,
                    on_queued=lambda reason: _publish_execution(rt, "queued", reason),
                )
            except DirectoryWaitCancelled:
                return False
        try:
            launch = launch_job_run(
                run_id=str(payload),
                execution=services.durable_store,
                root_session=session_state,
                scheduler=job_scheduler,
                llm=rt.llm,
                base_tools=rt.assembled_base_tools,
                every_tool=getattr(getattr(rt, "session_tools", None), "every_base_tool", None),
                permission_service=rt.permissions,
                background_runtime=background_runtime,
                lifecycle=rt.lifecycle,
                services=services,
                directory_coordinator=coordinator,
                directory_lease=lease,
            )
            if launch is not None:
                lease = None
        except Exception:
            logger.exception("durable task dispatch failed: %s", payload)
        finally:
            if lease is not None:
                lease.release()
        return False

    if event_type == "DURABLE_RUN_FINISHED":
        _render_job_run_finished(rt.autonomy_store, str(payload), rt)
        return False

    if event_type == "LOOP_DUE":
        if loop_registry is not None:
            _go_on_by_schedule(rt, loop_registry, str(payload))
        return False

    if event_type == "GOAL_DUE":
        event = goal_event(rt, payload)
        if event is not None:
            _wake(rt, event)
        return False

    if event_type == "AUTONOMY_ERROR":
        logger.error("autonomy scheduler error: %s", payload)
        _notice(rt, f"autonomy error: {payload}", code="notice.scheduler_failed", detail=payload)
        return False

    logger.warning("unknown session event: %s", event_type)
    return False
