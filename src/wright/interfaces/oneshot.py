"""Run one prompt without a terminal session, print the result and exit.

Standard output carries only the answer, one JSON object, or one JSON object
per line as the run goes, so scripts can read it; everything else goes to
standard error. Nobody is there to approve
anything: whatever would ask is refused and listed in the result.
"""

from __future__ import annotations

import argparse
import json
import shlex
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..application.composition.runtime import assemble_runtime
from ..application.session.directory import SessionDirectory, SessionDirectoryError
from ..application.session.service import SessionServiceError
from ..application.session_runtime.errors import SessionClosedError
from ..application.session_runtime.events import notice_display, notice_text
from ..application.tool_execution.validation import schema_problem
from ..application.workspace.journal import SessionChangeJournal
from ..application.workspace.modes import plan_ready
from ..common.errors import coded, error_display
from ..domain.policy.verifier import submitted_result
from .cli.args import BACKGROUND_WAIT_SECONDS, runtime_config_from_args
from .cli.startup import open_error_text
from .command_names import unknown_session_command
from .first_message import FirstMessage, one_shot_message
from .i18n import present, queue_text, t
from .interaction import InteractionHub
from .rendering.goal import goal_change
from .run_report import changed_files, report_runs
from .session_operations import session_operations
from .start_permissions import start_permissions

EXIT_OK, EXIT_FAILED, EXIT_INTERRUPTED = 0, 1, 130
_POLL_SECONDS = 0.02
# What becomes of a message. "unknown" is a turn whose process stopped.
_ENDED = frozenset({"completed", "failed", "cancelled", "unknown"})
# A finished background task queues its follow-up turn just after it ends.
_SETTLE_SECONDS = 0.3


class RefusingHub(InteractionHub):
    """Answers every question with no, and remembers what was asked."""

    attended = False

    def __init__(self) -> None:
        super().__init__()
        self.refused: list[dict[str, str]] = []
        self._subjects: dict[str, str] = {}

    def request(self, kind, payload, *, validator=None, cancelled=None) -> Any:
        del validator, cancelled
        if kind == "permission":
            allow = {"allow": str(payload["allow_rule"])} if payload.get("allow_rule") else {}
            self._refuse(tool=str(payload.get("tool_name", "")), subject=str(payload.get("subject", "")), **allow)
            return "deny"
        self._refuse(tool="ask_user", subject=str(payload.get("question", "")))
        return None

    def _refuse(self, **item: str) -> None:
        """Once each: a program may try its telemetry host again and again."""
        if item not in self.refused:
            self.refused.append(item)

    def on_event(self, event: Any) -> None:
        """List what the reviewer of ``auto`` stopped, too: nobody was asked about it."""
        payload = event.payload
        if event.type == "tool.planned":
            arguments = payload.get("arguments") or {}
            subject = next((arguments[key] for key in ("command", "file", "url", "task") if arguments.get(key)), "")
            self._subjects[payload["call_id"]] = str(subject)
        elif event.type == "tool.finished":
            subject = self._subjects.pop(payload["call_id"], "")
            audit = payload.get("permission_audit") or {}
            if audit.get("source") == "auto_review" and audit.get("decision") == "deny":
                reason = str((audit.get("review") or {}).get("reason") or payload.get("err") or "")
                self._refuse(tool=str(payload["name"]), subject=subject, reason=reason)


# What went wrong on the way and may explain a wait or lost work.
_TROUBLE = frozenset({
    "notice.model_retry", "notice.model_silent", "notice.model_reply_cut", "notice.context_overflow",
    "notice.compaction_failing", "notice.compaction_thrashing", "notice.rules_without_effect",
})


def _trouble(event: Any) -> str:
    """The text of an event that tells of trouble during the run, else an empty string."""
    code, params = notice_display(event.type, event.payload)
    if event.type != "system.checkpoint_error" and (event.type != "system.notice" or code not in _TROUBLE):
        return ""
    return present(code, params, fallback=notice_text(event.type, event.payload))


class TroubleLines:
    """Tells on standard error what goes wrong while the run goes on, each thing once in a row."""

    def __init__(self) -> None:
        self._last = ""

    def on_event(self, event: Any) -> None:
        text = _trouble(event)
        if text and text != self._last:
            self._last = text
            print(text, file=sys.stderr, flush=True)


class ProgressLines:
    """Writes what the run does as JSON lines, in a small format of its own.

    Wright's interface events change with the interfaces; scripts need fields
    that stay. Events of subagents carry the task they belong to.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._text: list[str] = []
        self._closed = False

    def write(self, kind: str, **fields: Any) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                print(json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)
            except OSError:  # nobody reads any more; the run itself goes on
                self._closed = True

    def on_event(self, event: Any) -> None:
        payload = event.payload
        agent = {"agent": payload["agent_task_id"]} if payload.get("agent_task_id") else {}
        if event.type == "content.delta" and not agent:
            self._text.append(str(payload.get("piece", "")))
        elif event.type == "content.final" and not agent:
            self._text.clear()  # the result holds the answer
        elif event.type == "tool.planned":
            text = "" if agent else "".join(self._text).strip()
            if text:
                self._text.clear()
                self.write("message", text=text)
            self.write("tool_start", id=payload["call_id"], tool=payload["name"], arguments=payload["arguments"], **agent)
        elif event.type == "tool.finished":
            ok = bool(payload.get("ok"))
            error = {} if ok else {"error": str(payload.get("err") or "")}
            self.write("tool_end", id=payload["call_id"], tool=payload["name"], ok=ok, **error, **agent)
        elif text := _trouble(event):
            self.write("notice", text=text, **agent)


@contextmanager
def _stopped_like_ctrl_c() -> Iterator[list[int]]:
    """Let a time limit, a cancelled job or a closed terminal end the run as Ctrl-C does, with a report.

    Holds the signal that came. A second one kills. One that the caller ignores, as ``nohup`` does, stays ignored.
    """
    received: list[int] = []
    before: dict[int, Any] = {}

    def restore() -> None:
        while before:
            signal.signal(*before.popitem())

    def handle(number: int, _frame: object) -> None:
        received.append(number)
        restore()
        raise KeyboardInterrupt

    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is not None and signal.getsignal(number) == signal.SIG_DFL:
                before[number] = signal.signal(number, handle)
    try:
        yield received
    finally:
        restore()


def run_once(args: argparse.Namespace) -> int:
    """Run ``args.prompt`` to the end and return the exit code, that of the signal when one ended it."""
    with _stopped_like_ctrl_c() as received:
        code = _run_once(args)
    return 128 + received[0] if received else code


def _run_once(args: argparse.Namespace) -> int:
    """Run ``args.prompt`` to the end, background work included, and return the exit code."""
    message = one_shot_message(args)
    prompt = message.text
    if not prompt.strip():
        raise SystemExit(t("cli.once.empty"))
    if args.resume == "":
        raise SystemExit(t("cli.once.resume_id"))
    schema = _result_schema(args.json_schema)
    args.start_permissions = start_permissions(args, for_run_only=True)
    config = runtime_config_from_args(args)
    workspace = Path(config.workspace or Path.cwd())
    hub = RefusingHub()
    started = time.monotonic()
    directory = opened = changes = None
    planned = False
    try:
        directory = SessionDirectory(
            workspace, base_args=args,
            # Due schedules belong to a host that stays open, not to this run.
            assemble=partial(assemble_runtime, start_automation=False, single_run=True, result_schema=schema),
            interface="-p", operations=session_operations, answers=False, takes_over=False,
        )
        opened = directory.open(
            environment=args.environment, model=config.model, resume=args.resume,
            continue_latest=config.continue_latest, interaction_broker=hub,
            fork=bool(getattr(args, "fork_session", False)),
        )
        if unknown := unknown_session_command(prompt, opened.service):
            raise SystemExit(t("cli.once.unknown", command=unknown))
        if opened.attached:
            result = _run_in_open_session(opened, message, args)
        else:
            result, changes = _run(opened, message, args, hub)
        planned = not opened.attached and result["status"] == "completed" and (
            args.permission_mode == "plan" or plan_ready(opened.runtime.session_state)
        )
    except (SessionDirectoryError, SessionServiceError) as exc:
        result = {"status": "failed", "answer": "", "error": open_error_text(exc, workspace), "error_code": error_display(exc)[0]}
    except KeyboardInterrupt:  # before the task began
        result = {"status": "cancelled", "answer": "", "error": "", "error_code": ""}
    finally:
        if directory is not None:
            directory.shutdown()
    if changes is not None:
        # Commands that still ran have only now ended, and what they wrote is recorded then.
        result["changes"] = changes()
    result.setdefault("unfinished", [])
    result.update(seconds=round(time.monotonic() - started, 1), refused=hub.refused)
    _print(result, args.output)
    if planned and args.output == "text" and not args.no_session_persistence:
        elsewhere = ["--workspace", str(config.workspace)] if config.workspace else []
        go_on = shlex.join([
            "wright", *elsewhere, "--resume", opened.session_id, "--permission-mode", "acceptEdits", "-p", t("cli.once.go_ahead"),
        ])
        print(t("cli.once.plan", command=go_on), file=sys.stderr)
    return {"completed": EXIT_OK, "cancelled": EXIT_INTERRUPTED}.get(result["status"], EXIT_FAILED)


def _result_schema(text: str | None) -> dict[str, Any] | None:
    """The schema of ``--json-schema``, written out or in a file. One that cannot be used ends the run before it starts."""
    if text is None:
        return None
    try:
        schema = json.loads(text if text.lstrip().startswith("{") else Path(text).expanduser().read_text(encoding="utf-8"))
        problem = schema_problem(schema)
    except (OSError, ValueError) as exc:
        problem = str(exc)
    if problem:
        raise SystemExit(t("cli.once.bad_schema", reason=problem))
    return schema


def _run(
    opened: Any, message: FirstMessage, args: argparse.Namespace, hub: RefusingHub,
) -> tuple[dict[str, Any], Callable[[], list[dict[str, Any]]]]:
    """The report, and what gives its changed files once every command has ended."""
    service, state = opened.service, opened.runtime.session_state
    if args.max_steps:
        state.max_steps = args.max_steps
    if args.output == "stream-json":
        progress = ProgressLines()
        progress.write("start", session_id=opened.session_id, workspace=str(opened.execution_root), model=state.model_name)
        service.publisher.add_listener(progress.on_event)
    else:
        service.publisher.add_listener(TroubleLines().on_event)
    service.publisher.add_listener(_WaitNotice())
    told: list[str] = []
    service.publisher.add_listener(partial(_keep_notices, told))
    goal_before = getattr(state.goal, "id", "")
    service.publisher.add_listener(hub.on_event)
    earlier, turns_before = set(state.runs), len(state.turns)
    calls_before = frozenset(state.tool_executions)
    usage_before = vars(state.session_usage())
    recorded_before = SessionChangeJournal(state).recorded_calls()
    command_id = uuid4().hex
    others = _OtherTurns(state, command_id)
    service.publisher.add_listener(others)
    service.submit(
        message.text, command_id, message.store_images(service), message.store_documents(service), references=[],
    )
    interrupted, unfinished = False, []
    try:
        unfinished = _wait(service, args.background_wait)
    except KeyboardInterrupt:
        interrupted = True
        service.stop_all()
    runs = [
        run for run_id, run in state.runs.items()
        if run_id not in earlier and not run.parent_run_id and (others.runs is None or run_id in others.runs)
    ]
    usage = {name: value - usage_before[name] for name, value in vars(state.session_usage()).items()}
    result = report_runs(state, runs, state.turns[turns_before:others.turns], usage, since=recorded_before)
    result["unfinished"] = unfinished
    if not runs and told:
        result["error"] = told[-1]  # a command that starts no work, or one that was written wrong
    if state.goal is not None and state.goal.id != goal_before:
        _add_goal(result, state.goal)
    if interrupted:
        result["status"] = "cancelled"
    if args.json_schema is not None:
        _add_result(result, submitted_result(state, calls_before))
    return result, partial(changed_files, state, runs, since=recorded_before)


def _keep_notices(told: list[str], event: Any) -> None:
    if event.type == "system.notice":
        told.append(present(*notice_display(event.type, event.payload), fallback=notice_text(event.type, event.payload)))


def _add_goal(result: dict[str, Any], goal: Any) -> None:
    """A run for a goal went well only when the goal is reached, however its last turn ended."""
    view = goal.view()
    result["goal"] = {name: view[name] for name in ("objective", "status", "code", "reason", "turns", "tokens")}
    if goal.status != "done" and result["status"] == "completed":
        code = "error.goal_not_reached"
        text = goal_change({**view, "judging": False})
        result.update(status="failed", error=text, error_code=code)


def _add_result(result: dict[str, Any], data: dict[str, Any] | None) -> None:
    """Whoever asked for data cannot use a run without it, however well it went otherwise."""
    result["structured_output"] = data
    if data is None and (result["status"] == "completed" or result["error_code"] == "error.check_limit"):
        code = "error.result_missing"
        result.update(status="failed", error=t(code), error_code=code)


def _run_in_open_session(opened: Any, message: FirstMessage, args: argparse.Namespace) -> dict[str, Any]:
    """Send the prompt to the process that runs the session, as the next turn, and report on that turn.

    Questions stay with the people there: this run neither answers nor waits
    for longer than they take.
    """
    refused = [
        flag for flag, value in (
            ("--model", args.model), ("--json-schema", args.json_schema), ("--permission-mode", args.permission_mode),
            ("--allow", args.allow), ("--deny", args.deny), ("--add-dir", args.add_dir), ("--max-steps", args.max_steps),
            ("--background-wait", args.background_wait != BACKGROUND_WAIT_SECONDS),
        ) if value
    ]
    if refused:
        raise coded(
            SessionServiceError(f"{', '.join(refused)} cannot be used with a session that is running elsewhere"),
            "error.once_session_running", options=", ".join(refused), session_id=opened.session_id,
        )
    service, command_id = opened.service, uuid4().hex
    follow = _FollowTurn(command_id, args.output, opened)
    opened.publisher.add_listener(follow)
    if service.view().get("execution") != "idle":
        print(t("cli.once.queued_after", interface=opened.owner.interface, pid=opened.owner.pid), file=sys.stderr)
    service.submit(
        message.text, command_id, message.store_images(service), message.store_documents(service),
        references=[], own_turn=True,
    )
    interrupted = False
    record: dict[str, Any] = {}
    while record.get("status") not in _ENDED:
        try:
            time.sleep(_POLL_SECONDS)
            record = service.command_status(command_id)
        except SessionClosedError:
            return follow.cut_off(opened)
        except KeyboardInterrupt:
            if interrupted:
                break
            interrupted = True
            if follow.started.is_set():
                service.stop_current()
            else:
                service.cancel_queued(uuid4().hex, command_id)
    # Its last events arrive just after the record; a slash command has no turn at all.
    follow.ended.wait(1.0)
    run_id = str(record.get("run_id") or "")
    try:
        result = opened.run("report_run", run_id if follow.started.is_set() else "")
    except SessionServiceError:  # the session closed just after the turn
        return follow.cut_off(opened)
    if not follow.started.is_set():
        result["status"] = "cancelled" if interrupted else str(record.get("status") or "failed")
    if interrupted:
        result["status"] = "cancelled"
    elif record.get("status") == "unknown":
        result.update(status="failed", error=t("error.session_owner_stopped"), error_code="error.session_owner_stopped")
    return result


class _FollowTurn:
    """Knows when this run's message has its turn, and passes only that turn on to the JSON lines."""

    def __init__(self, command_id: str, output: str, opened: Any) -> None:
        self._command_id = command_id
        self._progress = ProgressLines() if output == "stream-json" else None
        self._text: list[str] = []
        self._model = opened.runtime.session_state.model_name
        self.started = threading.Event()
        self.ended = threading.Event()
        if self._progress is not None:
            self._progress.write(
                "start", session_id=opened.session_id, workspace=str(opened.execution_root),
                model=self._model,
            )

    def cut_off(self, opened: Any) -> dict[str, Any]:
        """The report on a turn whose Wright went away: the reply as far as it came."""
        code = "error.session_owner_stopped"
        return {
            "status": "failed", "answer": "".join(self._text), "error": t(code), "error_code": code,
            "session_id": opened.session_id, "workspace": str(opened.execution_root), "model": self._model,
            "steps": 0, "usage": {}, "changes": [],
        }

    def __call__(self, event: Any) -> None:
        mine = event.payload.get("command_id") == self._command_id
        if self.started.is_set() and event.type == "content.delta" and not event.payload.get("agent_task_id"):
            self._text.append(str(event.payload.get("piece", "")))
        if event.type == "turn.started" and mine:
            self.started.set()
        elif event.type in {"turn.completed", "turn.failed", "turn.cancelled"} and mine:
            self.ended.set()
        elif self._progress is not None and self.started.is_set() and not self.ended.is_set():
            self._progress.on_event(event)


class _OtherTurns:
    """Where this run's own turns stop once someone who joined the session sends a message."""

    def __init__(self, state: Any, command_id: str) -> None:
        self._state = state
        self._command_id = command_id
        self.turns: int | None = None
        self.runs: set[str] | None = None

    def __call__(self, event: Any) -> None:
        other = event.payload.get("command_id")
        if event.type == "turn.started" and other and other != self._command_id and self.turns is None:
            self.turns, self.runs = len(self._state.turns), set(self._state.runs)


class _WaitNotice:
    """Tells on standard error what the run is waiting for, such as another session in the same directory."""

    def __init__(self) -> None:
        self._shown = ""

    def __call__(self, event: Any) -> None:
        reason = queue_text(event.payload) if event.type == "session.status_changed" else ""
        if reason and reason != self._shown:
            self._shown = reason
            print(t("cli.once.waiting", reason=reason), file=sys.stderr, flush=True)


def _wait(service: Any, background_seconds: float) -> list[str]:
    """Wait for the end of the work, and return the commands that were not waited for any longer.

    Some commands never end, such as one that watches files. The time starts again
    with every turn, so work the agent follows up on is not cut off.
    """
    idle_since = commands_since = None
    while idle_since is None or (time.monotonic() - idle_since < _SETTLE_SECONDS and service.may_be_woken()):
        time.sleep(_POLL_SECONDS)
        if not service.is_finished():
            idle_since = None
        elif idle_since is None:
            idle_since = time.monotonic()
        if not service.waits_only_for_commands():
            commands_since = None
        elif commands_since is None:
            commands_since = time.monotonic()
        elif time.monotonic() - commands_since >= max(background_seconds, _SETTLE_SECONDS):
            return service.unfinished_commands()
    return []


def _print(result: dict[str, Any], output: str) -> None:
    if output != "text":
        kind = {"type": "result"} if output == "stream-json" else {}
        print(json.dumps({**kind, **result}, ensure_ascii=False))
        return
    if result.get("structured_output") is not None:
        print(json.dumps(result["structured_output"], ensure_ascii=False))
    elif result["answer"] and "structured_output" not in result:
        print(result["answer"])
    if result["error"]:
        print(t("cli.once.failed", error=result["error"]), file=sys.stderr)
    for command in result["unfinished"]:
        print(t("cli.once.unfinished", command=command), file=sys.stderr)
    for item in result["refused"]:
        reason = f" ({item['reason']})" if item.get("reason") else ""
        print(t("cli.once.refused", tool=item["tool"], subject=item["subject"]) + reason, file=sys.stderr)
    if rules := list(dict.fromkeys(item["allow"] for item in result["refused"] if item.get("allow"))):
        print(t("cli.once.allow", options=" ".join(f"--allow {shlex.quote(rule)}" for rule in rules)), file=sys.stderr)


__all__ = ["ProgressLines", "RefusingHub", "run_once"]
