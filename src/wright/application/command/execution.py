"""Lifecycle owner for one session's shell executions.

Starts processes, stores bounded output, promotes foreground work to the
background, waits, terminates the owned process group, notifies completion,
and deletes logs on close. Session records stay free of handles and callbacks.
"""

from __future__ import annotations

import shutil
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

from ...common.constants import MAX_TOOL_WAIT_SECONDS
from ...core.local_ports import port_in_use, port_open_to_network, port_serves
from ...core.logger import get_logger
from ...core.temp_files import private_directory
from ...domain.gateway.runtime_protocols import ProcessHandle
from ...domain.gateway.runtime_types import ExecutionPath, SearchMatch
from ...domain.gateway.tool_capabilities import CommandLimits
from ...domain.model.command import CommandOutcome, CommandRecord
from ...domain.model.execution import WAIT_ENDED_BY_MESSAGE
from ...domain.policy.permission.scope import AccessScope
from ..execution.directory import current_directory_binding
from ..execution.identity import (
    ExecutionIdentity,
    ExecutionKindMismatch,
    ExecutionNotFound,
    ExecutionWaitCancelled,
)
from ..execution.paging import bounded_page_limit, decode_cursor, encode_cursor
from .output_log import DEFAULT_MAX_BYTES, CommandOutputLog, OutputSlice
from .sandbox_denial import (
    already_there_message,
    describe_sandbox_denial,
    needs_outside_message,
    network_denial_message,
    other_process_message,
    refusal_message,
    refused_file,
    sandbox_denial_message,
    withheld_message,
)

logger = get_logger(__name__)

MAX_OUTPUT_LIMIT = 32_000
_NOTICE_OUTPUT = 4_000
# A message from the user moves a foreground command to the background, but not
# one that is about to end.
_MESSAGE_GRACE_SECONDS = 10.0
# How long to wait for the end of the output once every process has exited. A
# child that left the process group can hold the pipe open, so it is bounded.
_DRAIN_SECONDS = 1.0
# How long a command that serves on a port may take until it answers there.
_SERVER_SECONDS = 60.0


class CommandCancelled(RuntimeError):
    """The invoking turn was cancelled. The owned process group was signaled."""
# Asking the system what a command listens on starts a program.
_SERVES_CHECK_SECONDS = 1.0
_NO_PORT_CHECK_SECONDS = 0.2
# A command sent to the background that has a typo ends within this.
_FAILS_AT_ONCE_SECONDS = 0.3
# How long what a command started may outlive it before the call stops waiting: enough for helpers on their way out.
_LEFTOVER_SECONDS = 1.0


@dataclass
class _LiveCommand:
    process: ProcessHandle
    log: CommandOutputLog
    done: threading.Event
    reader: threading.Thread | None = None
    background: bool = False
    notified: bool = False
    # The folder the command left the shell in, once it has ended.
    cwd: ExecutionPath | None = None
    cwd_reset: bool = False
    cwd_message: str = ""
    ports: tuple[int, ...] = ()
    search_text: Callable[..., Iterable[SearchMatch]] | None = None
    serves: bool = False
    serves_checked: float = float("-inf")
    # Ports it was found to listen on without having named them in ``ports``.
    found_ports: frozenset[int] = frozenset()
    ports_checked: float = float("-inf")
    # What to do once it has ended, before anyone learns that it has. None from then on.
    at_end: list[Callable[[], None]] | None = field(default_factory=list)


class CommandExecution:
    def __init__(
        self,
        session,
        identity: ExecutionIdentity,
        *,
        allow_background: bool = True,
        notify: Callable[[str], None] | None = None,
        max_output_bytes: int = DEFAULT_MAX_BYTES,
        limits: CommandLimits | None = None,
    ) -> None:
        self._session = session
        self._identity = identity
        self._allow_background = allow_background
        self._notify = notify
        self._max_output_bytes = max_output_bytes
        self.limits = limits or CommandLimits()
        self._shown_bytes = self.limits.shown_bytes
        self._hard_timeout = self.limits.hard_timeout
        self._live: dict[str, _LiveCommand] = {}
        self._lock = threading.RLock()
        self._log_dir: Path | None = None
        self._closed = False
        self._coordinator = None
        self._background_leases: dict[str, str] = {}

    def _logs(self) -> Path:
        """Made for the first command: most sessions and subagents that are opened run none."""
        with self._lock:
            if self._log_dir is None:
                self._log_dir = private_directory(f"wright-cmd-{self._session.session_id}-")
            return self._log_dir

    def execute(self, *, execution, **options) -> CommandOutcome:
        try:
            return self._execute(execution=execution, **options)
        finally:
            # Once the call returns, nobody is waiting on it to answer
            # questions; a command still running (backgrounded) is refused
            # new hosts instead.
            end = getattr(execution, "end_interaction", None)
            if callable(end):
                end()

    def _execute(
        self,
        *,
        command: str,
        timeout: int,
        run_in_background: bool,
        elsewhere: bool = False,
        execution,
        allow_background: bool,
        keep_leftovers: bool = False,
        emit_output: Callable[[str], None] | None,
        is_cancelled: Callable[[], bool],
        description: str = "",
        root_turn_id: str,
        run_id: str,
        access_scope: AccessScope | None,
        set_cwd: Callable[[ExecutionPath], None] | None,
        message_waiting: Callable[[], bool] | None = None,
    ) -> CommandOutcome:
        if self._closed:
            return CommandOutcome(False, "command runtime is closed", {"cwd": "."})
        background_allowed = self._allow_background and allow_background
        ports = tuple(getattr(getattr(execution, "grant", None), "listen_ports", ()))
        run_in_background = run_in_background or bool(ports)
        if run_in_background and not background_allowed:
            return CommandOutcome(
                False,
                "This Agent cannot create background tasks",
                self._cwd_payload(execution),
            )
        if execution is None:
            return CommandOutcome(False, "command tool requires an invocation authorization")
        taken = [port for port in ports if port_in_use(port)]
        if taken:
            return CommandOutcome(False, self._ports_taken(taken), self._cwd_payload(execution))
        active = self._session.active_run()
        root_turn_id = self._session.agent_root_turn_id or root_turn_id
        if active is not None:
            run_id = active.run_id
        try:
            # A test or a request can reach the server an earlier command runs.
            served = tuple(sorted(self.served_ports()))
            process = execution.start_shell(command, **({"reachable_ports": served} if served else {}))
        except FileNotFoundError:
            program = command.split()[0] if command.split() else command
            return CommandOutcome(False, f"command not found: {program}")
        except Exception as exc:
            return CommandOutcome(False, f"{type(exc).__name__}: {exc}")

        command_id = f"cmd_{uuid.uuid4().hex[:8]}"
        record = CommandRecord(
            command_id=command_id,
            command=command,
            description=" ".join(description.split()),
            root_turn_id=root_turn_id,
            run_id=run_id,
        )
        log = CommandOutputLog(
            self._logs(), command_id, max_bytes=self._max_output_bytes
        )
        live = _LiveCommand(
            process, log, threading.Event(), ports=ports, search_text=getattr(execution, "search_text", None),
        )
        if elsewhere:
            # In a folder chosen for this command alone: the session stays where it is.
            set_cwd = None
            live.cwd = ExecutionPath(execution.cwd().environment_id, str(self._session.get_cwd()))
        with self._lock:
            self._live[command_id] = live
        live.reader = threading.Thread(
            target=self._read_until_group_ends,
            args=(live, record, emit_output, execution, access_scope, set_cwd),
            daemon=True,
        )
        live.reader.start()

        if self._hard_timeout:
            watchdog = threading.Timer(self._hard_timeout, self._expire, args=(live, record))
            watchdog.daemon = True
            watchdog.start()
            threading.Thread(target=lambda: (live.done.wait(), watchdog.cancel()), daemon=True).start()
        if run_in_background:
            self._publish(command_id, record, live, announce=False)
            servers = {}
            if ports:
                servers = self._await_servers(
                    live, min(timeout, _SERVER_SECONDS), is_cancelled,
                    confined=getattr(execution.grant, "execution_mode", "") == "sandbox",
                )
            else:
                live.done.wait(timeout=min(timeout, _FAILS_AT_ONCE_SECONDS))
            with self._lock:
                # From here on its end is news. An end this result already tells is none.
                ended = live.done.is_set()
                live.notified = ended
            if ended:
                outcome = self._ended(record, live, execution, self._page(live, None, self._shown_bytes))
                message = "The command has already ended; nothing runs in the background."
                return replace(outcome, data={
                    "message": message, **outcome.data, "command_id": command_id, "terminal": True, **servers,
                })
            return CommandOutcome(True, data={
                **self._background_payload(command_id, execution, timed_out=False), **servers,
            })

        started = time.monotonic()
        deadline = started + timeout
        for_message = False
        shell_ended: float | None = None
        while not live.done.is_set():
            if shell_ended is None and process.poll() is not None:
                shell_ended = time.monotonic()
            if shell_ended is not None and time.monotonic() - shell_ended >= _LEFTOVER_SECONDS and process.group_alive():
                return self._ended_with_leftovers(
                    record, live, execution, access_scope, set_cwd,
                    keep=background_allowed or keep_leftovers, announce=background_allowed,
                )
            if is_cancelled():
                record.cancel_requested = True
                record.cancel_reason = "shell cancelled"
                process.terminate()
                live.done.wait(timeout=2)
                page = self._page(live, None, self._shown_bytes)
                self._drop_unpublished(command_id, live)
                # What it printed and changed until then is as real as if it had ended by itself.
                return CommandOutcome(
                    False,
                    "The command was cancelled before it ended. The output is what it had printed until then.",
                    {**self._output_fields(page), **self._cwd_payload(execution, live.cwd), "returncode": process.returncode},
                    cancelled=True,
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if (
                background_allowed and message_waiting is not None
                and time.monotonic() - started >= _MESSAGE_GRACE_SECONDS and message_waiting()
            ):
                for_message = True
                break
            live.done.wait(timeout=min(0.05, remaining))

        if not live.done.is_set():
            if not background_allowed:
                record.cancel_requested = True
                record.cancel_reason = f"Command exceeded {timeout}s"
                process.terminate()
                live.done.wait(timeout=2)
                page = self._page(live, None, self._shown_bytes)
                self._drop_unpublished(command_id, live)
                return CommandOutcome(
                    False,
                    f"Command was stopped after {timeout}s: this Agent cannot use the background. If it needs "
                    f"longer, run it again with a larger timeout (up to {MAX_TOOL_WAIT_SECONDS}).",
                    {**self._output_fields(page), **self._cwd_payload(execution, live.cwd), "timed_out": True},
                )
            self._publish(command_id, record, live)
            data = self._background_payload(command_id, execution, timed_out=not for_message)
            why = "The user sent a message, so the command" if for_message else f"Command exceeded {timeout}s and"
            data["message"] = (
                f"{why} is running in the background "
                f"as command_id {command_id}. You are told when it ends. Use shell_output to look at it before "
                "(set timeout to wait), or shell_kill."
            )
            data["output_so_far"] = data.pop("output")
            return CommandOutcome(True, data=data)

        page = self._page(live, None, self._shown_bytes)
        if page.truncated:
            # Registered only so the other pages can be read; the caller has the result.
            self._publish(command_id, record, live, announce=False)
        else:
            self._drop_unpublished(command_id, live)
        return self._ended(record, live, execution, page)

    def _ended_with_leftovers(
        self, record: CommandRecord, live: _LiveCommand, execution, access_scope, set_cwd, *, keep: bool, announce: bool,
    ) -> CommandOutcome:
        """The command is over, as after ``server &``, and something it started runs on."""
        if keep:
            self._apply_cwd(live.process, execution, access_scope, set_cwd, record)
            self._publish(record.command_id, record, live, announce=announce)
            note = (
                f"The command itself has ended. What it left running goes on in the background as command_id {record.command_id}. "
                + ("You are told when it ends. " if announce else "")
                + "Use shell_output to look at it, or shell_kill to stop it."
            )
        else:
            record.cancel_requested = True
            record.cancel_reason = "left running by a command without a background"
            live.process.terminate()
            live.done.wait(timeout=2)
            note = "What the command left running was stopped: this Agent cannot use the background."
        outcome = self._ended(record, live, execution, self._page(live, None, self._shown_bytes))
        said = outcome.data.get("message")
        data = {**outcome.data, "message": f"{said} {note}" if said else note}
        if keep:
            data |= {"command_id": record.command_id, "left_running": True}
        elif not data.get("truncated"):
            self._drop_unpublished(record.command_id, live)
        else:
            self._publish(record.command_id, record, live, announce=False)
        return replace(outcome, data=data)

    def _ended(self, record: CommandRecord, live: _LiveCommand, execution, page: OutputSlice) -> CommandOutcome:
        """The result of a command that has ended."""
        process = live.process
        data = {
            "returncode": process.returncode,
            **self._output_fields(page),
            **self._cwd_payload(execution, live.cwd),
        }
        if live.cwd_reset:
            data["cwd_reset"] = True
            data["message"] = live.cwd_message
        if page.truncated:
            data["command_id"] = record.command_id
        if record.disposition == "unknown":
            data["outcome"] = "unconfirmed"
        network_denials = _told_by(process, "network_denials")
        if network_denials:
            data["network_denials"] = network_denials
            data["message"] = network_denial_message(network_denials, succeeded=process.returncode == 0)
        if process.returncode == 0:
            return CommandOutcome(True, data=data)
        grant = getattr(execution, "grant", None)
        if process_hint := other_process_message(page.text, grant, self._left_running(), record.command):
            data["message"] = process_hint
        elif (denial := describe_sandbox_denial(page.text, grant)) is not None:
            refusals = _told_by(process, "sandbox_refusals")
            if not denial["path"] and (path := refused_file(refusals)):
                # The output does not say what it was; the system does.
                denial = describe_sandbox_denial(page.text, grant, path) or denial
            data["sandbox_denial"] = denial
            data["message"] = sandbox_denial_message(denial)
        elif hint := (
            needs_outside_message(page.text, grant)
            or already_there_message(record.command, page.text, self._cwd_payload(execution)["cwd"])
            or withheld_message(page.text, _told_by(process, "withheld_variables"))
            or (not network_denials and refusal_message(_told_by(process, "sandbox_refusals"), page.text))
        ):
            data["message"] = hint
        return CommandOutcome(
            False,
            f"Command exited with code {process.returncode}",
            data,
        )

    def _left_running(self) -> list[tuple[str, str]]:
        return [(record.command_id, record.command) for record in self._session.list_commands()
                if self._status(record) == "running"]

    def at_end(self, command_id: str, action: Callable[[], None]) -> None:
        """Run ``action`` when the command has ended, or now if it has.

        Whoever waits for the command goes on only after it.
        """
        with self._lock:
            live = self._live.get(command_id)
            if live is not None and live.at_end is not None:
                live.at_end.append(action)
                return
        action()

    def _run_at_end(self, live: _LiveCommand) -> None:
        with self._lock:
            actions, live.at_end = live.at_end or [], None
        for action in actions:
            try:
                action()
            except Exception:
                logger.exception("what was to follow a command failed")

    def served_ports(self) -> frozenset[int]:
        """Ports this session's running commands serve on, named with ``ports`` or not."""
        with self._lock:
            running = [live for live in self._live.values() if not live.done.is_set()]
        return frozenset(port for live in running for port in (*live.ports, *self._found_ports(live)))

    @staticmethod
    def _found_ports(live: _LiveCommand) -> frozenset[int]:
        """The model often starts a server without saying so. One that has just begun may listen any moment."""
        if live.ports or not live.background:
            return frozenset()
        if time.monotonic() - live.ports_checked >= (_SERVES_CHECK_SECONDS if live.found_ports else _NO_PORT_CHECK_SECONDS):
            find = getattr(live.process, "listening_ports", None)
            live.found_ports = find() if callable(find) else frozenset()
            live.ports_checked = time.monotonic()
        return live.found_ports

    def _ports_taken(self, taken: list[int]) -> str:
        own = self.served_ports()
        names = ", ".join(map(str, taken))
        if own.issuperset(taken):
            return f"Port {names} is served by a command you already started. Use it, or stop that command first (shell_output without a command_id lists them, shell_kill stops one)."
        return f"Port {names} is in use by another program on this computer. Choose another port."

    @staticmethod
    def _await_servers(
        live: _LiveCommand, timeout: float, is_cancelled: Callable[[], bool], *, confined: bool,
    ) -> dict:
        deadline = time.monotonic() + timeout
        waiting = list(live.ports)
        while waiting and not live.done.is_set() and not is_cancelled() and time.monotonic() < deadline:
            waiting = [port for port in waiting if not port_serves(port)]
            if waiting:
                live.done.wait(timeout=0.1)
        ready = [port for port in live.ports if port not in waiting]
        data: dict = {"serving": [f"http://localhost:{port}" for port in ready]}
        notes = []
        if live.done.is_set():
            notes.append("The command ended, so nothing is served. Its output says why.")
        elif waiting:
            notes.append(
                f"Nothing answers on port {', '.join(map(str, waiting))} yet. If the output names another port, stop the "
                "command and start it again with that port in ports, or make the program use the port you asked for."
            )
        if ready and confined:
            notes.append(
                "Other commands run in a sandbox of their own and cannot connect to it. Check it with browser_open; "
                "browser_eval can send it requests with fetch()."
            )
        if exposed := [port for port in ready if port_open_to_network(port)]:
            data["open_to_network"] = exposed
            notes.append(
                f"Port {', '.join(map(str, exposed))} listens on all addresses, so other devices in the network may "
                "reach it. Restart the server so that it listens on localhost only, unless the user wants this; tell them."
            )
        if notes:
            data["server_note"] = " ".join(notes)
        return data

    @staticmethod
    def _expire(live, record) -> None:
        if live.done.is_set():
            return
        record.cancel_requested = True
        record.cancel_reason = "Configured Shell time limit reached"
        live.process.terminate()

    def _limit(self, limit: int | None) -> int:
        if limit is None:
            return self._shown_bytes
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        most = max(MAX_OUTPUT_LIMIT, self._shown_bytes)
        if limit < 1 or limit > most:
            raise ValueError(f"limit must be between 1 and {most}")
        return limit

    def get(
        self, command_id: str, *, offset: int | None = None, limit: int | None = None,
        pattern: str = "",
    ) -> dict:
        self._identity.require(command_id, "command")
        record = self._require_record(command_id)
        return self._view(record, offset=_bounded_offset(offset), limit=self._limit(limit), pattern=pattern)

    def wait(
        self,
        command_id: str,
        *,
        timeout: float,
        offset: int | None = None,
        limit: int | None = None,
        pattern: str = "",
        cancellation_check: Callable[[], bool] | None = None,
        message_waiting: Callable[[], bool] | None = None,
    ) -> dict:
        if timeout < 0:
            raise ValueError("timeout must be >= 0")
        self._identity.require(command_id, "command")
        record = self._require_record(command_id)
        live = self._live.get(command_id)
        offset = _bounded_offset(offset)
        limit = self._limit(limit)
        if live is None:
            view = self._view(record, offset=offset, limit=limit, pattern=pattern)
            view["wait_completed"] = view["terminal"]
            view["wait_timed_out"] = not view["terminal"]
            return view
        deadline = time.monotonic() + timeout
        timed_out = for_message = False
        while not live.done.is_set():
            if cancellation_check is not None and cancellation_check():
                raise ExecutionWaitCancelled(command_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            if message_waiting is not None and message_waiting():
                for_message = True
                break
            live.done.wait(timeout=min(0.05, remaining))
        view = self._view(record, offset=offset, limit=limit, pattern=pattern)
        view["wait_completed"] = bool(view["terminal"])
        view["wait_timed_out"] = timed_out and not view["terminal"]
        if for_message and not view["terminal"]:
            view["message"] = WAIT_ENDED_BY_MESSAGE
        return view

    def terminate(self, command_id: str, reason: str = "terminated by tool") -> dict:
        self._identity.require(command_id, "command")
        record = self._require_record(command_id)
        live = self._live.get(command_id)
        already = record.disposition != "running"
        if live is None or live.done.is_set():
            view = self._view(record, offset=None, limit=self._shown_bytes)
            view["already_terminal"] = already or view["terminal"]
            view["terminated"] = False
            return view
        record.cancel_requested = True
        record.cancel_reason = reason[:1_000]
        stopped = live.process.terminate()
        live.done.wait(timeout=2)
        view = self._view(record, offset=None, limit=self._shown_bytes)
        view["already_terminal"] = False
        view["terminated"] = bool(stopped and view["terminal"])
        if not view["terminated"]:
            view["message"] = (
                "Termination was requested. The command has not exited yet."
            )
        return view

    def list(
        self,
        *,
        scope: str = "current_user_turn",
        status: str | None = None,
        root_turn_id: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict:
        if scope not in {"current_user_turn", "session"}:
            raise ValueError("scope must be current_user_turn or session")
        if scope == "session":
            root_turn_id = None
        elif root_turn_id is None:
            root_turn_id = self._session.agent_root_turn_id
        limit = bounded_page_limit(limit)
        records = self._session.list_commands()
        if status is not None:
            records = [
                record for record in records
                if self._status(record) == status
            ]
        if root_turn_id is not None:
            records = [
                record for record in records if record.root_turn_id == root_turn_id
            ]
        records.sort(key=lambda record: (record.created_at, record.command_id), reverse=True)
        if cursor is not None:
            created_at, row_id = decode_cursor(cursor)
            records = [
                record for record in records
                if (record.created_at, record.command_id) < (created_at, row_id)
            ]
        page = records[:limit]
        next_cursor = None
        if len(records) > limit and page:
            last = page[-1]
            next_cursor = encode_cursor(last.created_at, last.command_id)
        return {
            "count": len(page),
            "next_cursor": next_cursor,
            "scope": scope,
            "commands": [
                self._view(record, offset=0, limit=500, summary=True) for record in page
            ],
        }

    def notice(self, command_id: str) -> dict | None:
        record = self._session.get_command(command_id)
        if record is None:
            return None
        view = self._view(record, offset=None, limit=_NOTICE_OUTPUT)
        whole = not view["truncated"] and view["next_offset"] is None
        body = {
            "command_id": command_id[:100],
            "object": "command",
            "run_id": record.run_id,
            "status": view["status"],
            "root_turn_id": record.root_turn_id[:180],
            "description": record.command[:500],
            "result": "",
            "output": view["output"],
            "error": view["error"][:1_000],
            "returncode": view["returncode"],
            "cancel_requested": view["cancel_requested"],
            "cancel_reason": view["cancel_reason"][:500],
        }
        if view["status"] == "unknown":
            body["outcome"] = "unconfirmed"
            body["note"] = (
                "Status cannot be confirmed. This is not a successful completion."
            )
        if not whole:
            follow_up = "Part of the output is left out. Find lines in it with shell_output and this command_id."
        elif view["output"].strip():
            follow_up = "This is all it printed; there is nothing more to read with shell_output."
        else:
            follow_up = "It printed nothing. If the command sent its output to a file, read that file."
        return {
            "type": "task_notification",
            "follow_up": follow_up,
            "task": body,
        }

    def has_live(self) -> bool:
        """Whether a command started by this session still has a process tree.

        ``done`` is set only after the owned group has exited, so a finished
        reader means that command's process tree is idle.
        """

        with self._lock:
            return any(not live.done.is_set() for live in self._live.values())

    def in_background(self) -> list[dict]:
        """The commands that run on without a call waiting for them, oldest first."""
        with self._lock:
            running = [
                (command_id, live) for command_id, live in self._live.items() if live.background and not live.done.is_set()
            ]
        return [
            {
                "id": command_id, "name": record.description or record.command, "command": record.command,
                "started_at": record.started_at, "ports": sorted({*live.ports, *self._found_ports(live)}),
            }
            for command_id, live in running if (record := self._session.get_command(command_id)) is not None
        ]

    def unfinished(self) -> list[str]:
        """The running commands that may still end by themselves; one that serves a port does not."""
        with self._lock:
            running = [(command_id, live) for command_id, live in self._live.items() if not live.done.is_set()]
        found = []
        for command_id, live in running:
            record = self._session.get_command(command_id)
            if not self._is_server(live) and record is not None:
                found.append(record.command)
        return found

    @staticmethod
    def _is_server(live: _LiveCommand) -> bool:
        """Named with ``ports``, or found to listen. A program may take a while to begin with that."""
        if live.ports or live.serves:
            return True
        if time.monotonic() - live.serves_checked >= _SERVES_CHECK_SECONDS:
            listens = getattr(live.process, "listens", None)
            live.serves = bool(callable(listens) and listens())
            live.serves_checked = time.monotonic()
        return live.serves

    def close(self) -> tuple[str, ...]:
        with self._lock:
            if self._closed:
                return ()
            self._closed = True
            items = list(self._live.items())
        terminated: list[str] = []
        for command_id, live in items:
            record = self._session.get_command(command_id)
            if not live.done.is_set():
                if record is not None and record.disposition == "running":
                    record.cancel_requested = True
                    record.cancel_reason = "runtime shutdown"
                live.process.terminate()
                live.done.wait(timeout=2)
                terminated.append(command_id)
            live.log.discard()
        with self._lock:
            self._live.clear()
            if self._log_dir is not None:
                shutil.rmtree(self._log_dir, ignore_errors=True)
        return tuple(terminated)

    def attach_directory(self, coordinator) -> None:
        """Record directory occupancy for background processes this session owns."""

        self._coordinator = coordinator

    def _retain_background(self, command_id: str) -> None:
        binding = current_directory_binding()
        coordinator = self._coordinator or (binding.coordinator if binding is not None else None)
        if binding is None or coordinator is None or command_id in self._background_leases:
            return
        lease = coordinator.retain(
            binding.lease.lease_id,
            kind="background",
            holder_id=command_id,
            session_id=self._session.session_id,
            label=f"background command {command_id}",
        )
        self._background_leases[command_id] = lease.lease_id
        live = self._live.get(command_id)
        if live is not None and live.done.is_set():
            self._release_background(command_id)

    def _release_background(self, command_id: str) -> None:
        lease_id = self._background_leases.pop(command_id, None)
        coordinator = self._coordinator
        if lease_id and coordinator is not None:
            coordinator.release(lease_id)

    def _publish(
        self, command_id: str, record: CommandRecord, live: _LiveCommand, *, announce: bool = True
    ) -> None:
        self._session.register_command(record)
        notify = False
        with self._lock:
            live.background = True
            live.notified = live.notified or not announce
            if live.done.is_set() and not live.notified:
                live.notified = True
                notify = True
        self._retain_background(command_id)
        if notify:
            self._emit_done(command_id)

    def _drop_unpublished(self, command_id: str, live: _LiveCommand) -> None:
        if self._session.get_command(command_id) is not None:
            return
        with self._lock:
            self._live.pop(command_id, None)
        live.log.discard()

    def _read_until_group_ends(
        self,
        live: _LiveCommand,
        record: CommandRecord,
        emit_output: Callable[[str], None] | None,
        execution,
        access_scope: AccessScope | None,
        set_cwd: Callable[[ExecutionPath], None] | None,
    ) -> None:
        process = live.process
        drain_deadline: float | None = None
        quiet_since = time.monotonic()
        try:
            while True:
                chunk = process.read_output(65_536)
                if chunk:
                    quiet_since = time.monotonic()
                    live.log.append(chunk)
                    if emit_output is not None:
                        emit_output(chunk.decode("utf-8", errors="replace"))
                    continue
                if drain_deadline is None:
                    # The leader can exit before its children. An empty read is not
                    # the end of the execution while any owned group member remains.
                    if process.poll() is None:
                        # A server may run for days without a word.
                        time.sleep(0.02 if time.monotonic() - quiet_since < 2 else 0.1)
                        continue
                    if process.group_alive():
                        time.sleep(0.05)
                        continue
                    drain_deadline = time.monotonic() + _DRAIN_SECONDS
                # Everyone has exited, but their last output may still be on its
                # way from the pipe; only None says there is no more.
                if chunk is None or time.monotonic() >= drain_deadline:
                    break
                time.sleep(0.005)
            try:
                process.wait(timeout=2)
            except Exception:
                logger.debug("command wait failed", exc_info=True)
            self._settle(record, process)
            if not live.background:
                self._apply_cwd(process, execution, access_scope, set_cwd, record)
        finally:
            self._run_at_end(live)
            live.done.set()
            self._release_background(record.command_id)
            notify = False
            with self._lock:
                if live.background and not live.notified:
                    live.notified = True
                    notify = True
            if notify:
                self._emit_done(record.command_id)

    def _settle(self, record: CommandRecord, process: ProcessHandle) -> None:
        record.ended_at = time.time()
        record.returncode = process.returncode
        if record.disposition == "unknown":
            return
        if process.group_alive() or process.returncode is None:
            record.disposition = "unknown"
        elif record.cancel_requested:
            record.disposition = "cancelled"
        elif process.returncode == 0:
            record.disposition = "completed"
        else:
            record.disposition = "failed"

    def _apply_cwd(self, process, execution, access_scope, set_cwd, record) -> None:
        new_cwd = process.cwd_result()
        if new_cwd is None or set_cwd is None:
            return
        live = next(
            (item for item in self._live.values() if item.process is process),
            None,
        )
        if access_scope is not None and access_scope.classify(new_cwd.value).value in {"outside", "forbidden"}:
            origin = ExecutionPath(new_cwd.environment_id, str(access_scope.origin))
            set_cwd(origin)
            if live is not None:
                live.cwd = origin
                live.cwd_reset = True
                live.cwd_message = f"Shell cwd was reset to {access_scope.origin}"
            return
        set_cwd(new_cwd)
        if live is not None:
            live.cwd = new_cwd

    def _view(
        self,
        record: CommandRecord,
        *,
        offset: int | None,
        limit: int,
        pattern: str = "",
        summary: bool = False,
    ) -> dict:
        live = self._live.get(record.command_id)
        status = self._status(record)
        if live is None and record.disposition == "running":
            page = OutputSlice("", offset or 0, None, 0, False)
        else:
            page = self._page(live, 0 if summary else offset, 500 if summary else limit, pattern)
        text_limit = 500 if summary else limit
        fields = self._output_fields(page)
        if summary:
            fields["output"] = fields["output"][:text_limit]
        view = {
            "command_id": record.command_id,
            "status": status,
            "terminal": status != "running",
            "description": record.command[: 500 if summary else 2_000],
            "error": (
                f"Command exited with code {record.returncode}"
                if status == "failed" and record.returncode is not None else ""
            )[:text_limit],
            "returncode": record.returncode if status != "running" else None,
            "cancel_requested": record.cancel_requested,
            "cancel_reason": record.cancel_reason[:text_limit],
            "created_at": record.created_at,
            "started_at": record.started_at,
            "ended_at": record.ended_at,
            **({"ports": list(live.ports)} if live is not None and live.ports else {}),
            **fields,
        }
        if status == "unknown":
            view["outcome"] = "unconfirmed"
            if not summary:
                view["note"] = (
                    "Status cannot be confirmed. This is not a successful completion."
                )
        elif view["terminal"]:
            view["outcome"] = status
        else:
            view["outcome"] = "waiting"
        denials = _told_by(live.process, "network_denials") if live is not None else []
        if denials:
            view["network_denials"] = denials
            if not summary:
                view["network_message"] = network_denial_message(denials, succeeded=status == "completed")
        if record.cancel_requested and status == "running":
            view["message"] = (
                "Termination was requested. The command has not exited yet."
            )
        return view

    def _status(self, record: CommandRecord) -> str:
        live = self._live.get(record.command_id)
        if live is None and record.disposition == "running":
            return "unknown"
        if live is not None and not live.done.is_set():
            return "running"
        return record.disposition

    def _page(self, live: _LiveCommand | None, offset: int | None, limit: int, pattern: str = "") -> OutputSlice:
        """One page from ``offset``; without an offset, the beginning and the end. With a pattern, its lines."""
        if live is None:
            return OutputSlice("", offset or 0, None, 0, False)
        if pattern:
            return live.log.search(partial(live.search_text, pattern=pattern), offset or 0, limit)
        return live.log.read_ends(limit) if offset is None else live.log.read(offset, limit)

    def _require_record(self, command_id: str) -> CommandRecord:
        record = self._session.get_command(command_id)
        if record is None:
            raise ExecutionNotFound("command", command_id)
        return record

    def _background_payload(self, command_id: str, execution, *, timed_out: bool) -> dict:
        live = self._live[command_id]
        page = self._page(live, None, self._shown_bytes)
        data = {
            "command_id": command_id,
            "timed_out": timed_out,
            "message": (
                f"Command is running in the background as command_id {command_id}. "
                "You are told when it ends. Use shell_output to look at it before (set timeout to wait), or shell_kill."
            ),
            **self._output_fields(page),
            **self._cwd_payload(execution, live.cwd),
        }
        return data

    def _emit_done(self, command_id: str) -> None:
        if self._notify is None:
            return
        try:
            self._notify(command_id)
        except Exception:
            logger.debug("command completion notification failed", exc_info=True)

    @staticmethod
    def _output_fields(page: OutputSlice) -> dict:
        return {
            "output": page.text,
            "offset": page.offset,
            "next_offset": page.next_offset,
            "truncated": page.truncated,
            "storage_truncated": page.storage_truncated,
        }

    @staticmethod
    def _cwd_payload(execution, now: ExecutionPath | None = None) -> dict:
        """``now`` is where the command left the shell; the grant only knows where it started."""
        if execution is None:
            return {"cwd": "."}
        return {"cwd": execution.display_path(now or execution.cwd())}


def _told_by(process, name: str) -> list:
    """What a backend may tell about a command; empty for one that cannot."""
    collect = getattr(process, name, None)
    try:
        return list(collect()) if callable(collect) else []
    except Exception:
        return []


def _bounded_offset(offset: int | None) -> int | None:
    if offset is None:
        return None
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be an integer >= 0")
    return offset


# Re-export mismatch so command tools can catch one module's errors.
__all__ = [
    "MAX_OUTPUT_LIMIT",
    "CommandCancelled",
    "CommandExecution",
    "CommandOutcome",
    "ExecutionKindMismatch",
    "ExecutionNotFound",
    "ExecutionWaitCancelled",
]
