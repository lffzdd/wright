"""Regressions for command ownership, output paging, and store races."""

from __future__ import annotations

import os
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tests.runtime_helpers import posix_only, tool_runtime_for_session
from wright.application.command.execution import CommandExecution
from wright.application.execution.identity import bind_identity
from wright.application.session_runtime.live_resources import RuntimeResources
from wright.application.tool_execution.command_control import (
    shell_kill,
    shell_output,
)
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.model.session import Session
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.tools.command import execute_command


def _session(tmp_path: Path) -> Session:
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    return session


def _runtime(session: Session, tmp_path: Path, **kwargs):
    return tool_runtime_for_session(session, workspace_dir=tmp_path, **kwargs)


def _stopped(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _host_pids_matching(marker: str) -> list[int]:
    """Find processes by command line from the host's view.

    A PID printed inside the sandbox belongs to its PID namespace and means
    nothing to os.kill() out here, so the child is found by a unique argv.
    """
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as handle:
                argv = handle.read().split(b"\0")
        except OSError:
            continue
        if marker.encode() in argv:
            found.append(int(entry))
    return found


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="needs /proc")
def test_parent_exit_does_not_leave_owned_children(tmp_path):
    session = _session(tmp_path)
    runtime = _runtime(session, tmp_path)
    marker = f"30.{os.getpid()}{int(time.time() * 1000) % 100000}"
    launched = execute_command(
        f"sleep {marker} & wait",
        run_in_background=True,
        runtime=runtime,
    )
    assert launched.ok
    command_id = launched.data["command_id"]
    deadline = time.monotonic() + 10
    while not _host_pids_matching(marker) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _host_pids_matching(marker)
    observed = shell_output(command_id, runtime=runtime)
    assert observed.data["status"] == "running"
    terminated = shell_kill(command_id, runtime=runtime)
    assert terminated.data["terminated"] is True
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and _host_pids_matching(marker):
        time.sleep(0.02)
    assert not _host_pids_matching(marker)


@posix_only
def test_ignored_sigterm_is_escalated_on_the_owned_group(tmp_path):
    session = _session(tmp_path)
    runtime = _runtime(session, tmp_path)
    code = (
        "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    )
    launched = execute_command(
        f"{shlex.quote(str(Path(sys.executable).resolve()))} -S -c {shlex.quote(code)}",
        run_in_background=True,
        runtime=runtime,
    )
    command_id = launched.data["command_id"]
    time.sleep(0.2)
    terminated = shell_kill(command_id, runtime=runtime)
    assert terminated.data["terminated"] is True
    assert terminated.data["status"] == "cancelled"


@posix_only
def test_output_pages_keep_both_ends_and_mark_truncation(tmp_path):
    session = _session(tmp_path)
    identity = bind_identity(session)
    commands = CommandExecution(session, identity, max_output_bytes=32)
    runtime = _runtime(
        session,
        tmp_path,
        runtime_resources=RuntimeResources(
            session.session_id, commands=commands, identity=identity
        ),
    )
    plain = execute_command("printf abc", runtime=runtime)
    assert plain.ok
    assert plain.data["output"] == "abc"
    assert plain.data["truncated"] is False

    payload = "x" * 80
    large = execute_command(f"printf {shlex.quote(payload)}", runtime=runtime)
    assert large.ok
    assert large.data["storage_truncated"] is True
    assert "[48 bytes were not kept" in large.data["output"]
    command_id = large.data["command_id"]
    first = shell_output(command_id, offset=0, limit=10, runtime=runtime)
    assert first.data["output"] == "x" * 10
    assert first.data["next_offset"] == 10
    rest = shell_output(command_id, offset=first.data["next_offset"], limit=100, runtime=runtime)
    assert rest.data["output"].startswith("x" * 6 + "\n[48 bytes were not kept")
    assert rest.data["next_offset"] == 64
    end = shell_output(command_id, offset=64, limit=100, runtime=runtime)
    assert end.data["output"] == "x" * 16
    assert end.data["next_offset"] is None


def test_cancel_waits_for_the_running_transition(tmp_path):
    store = AutonomyStore(tmp_path / "tasks.db", session_id="s", workspace_dir=tmp_path)
    store.create_job(
        name="race",
        prompt="race",
        trigger=TriggerSpec(type="once", run_at=0),
        now=0,
    )
    run_id = store.materialize_due(now=0)[0]
    claimed = store.claim_next_run(owner_id="worker", now=0)
    assert claimed is not None and claimed.status == "dispatched"

    other = sqlite3.connect(store.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    other.execute(
        "UPDATE durable_runs SET status = 'running', started_at = 1 WHERE id = ?",
        (run_id,),
    )
    box: dict = {}

    def cancel() -> None:
        box["result"] = store.cancel_run(run_id, "stop")

    thread = threading.Thread(target=cancel)
    thread.start()
    time.sleep(0.2)
    assert thread.is_alive()
    other.execute("COMMIT")
    thread.join(2)
    assert not thread.is_alive()
    result = box["result"]
    assert result.cooperative is True
    assert result.run.status == "running"
    assert result.run.cancel_requested is True
    assert result.run.ended_at is None
    other.close()
    store.close()


def test_start_does_not_overwrite_a_committed_cancel(tmp_path):
    store = AutonomyStore(tmp_path / "tasks.db", session_id="s", workspace_dir=tmp_path)
    store.create_job(
        name="race",
        prompt="race",
        trigger=TriggerSpec(type="once", run_at=0),
        now=0,
    )
    run_id = store.materialize_due(now=0)[0]
    store.claim_next_run(owner_id="worker", now=0)
    other = sqlite3.connect(store.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    other.execute(
        "UPDATE durable_runs SET status = 'cancelled', ended_at = 2 WHERE id = ?",
        (run_id,),
    )
    box: dict = {}

    def start() -> None:
        try:
            box["result"] = store.start_run(run_id, owner_id="worker")
        except Exception as exc:
            box["error"] = exc

    thread = threading.Thread(target=start)
    thread.start()
    time.sleep(0.2)
    assert thread.is_alive()
    other.execute("COMMIT")
    thread.join(2)
    assert "error" in box
    assert store.get_run(run_id).status == "cancelled"
    other.close()
    store.close()


def test_a_command_that_ends_at_once_still_reports_its_result(tmp_path, monkeypatch):
    # The leader is already a zombie when its group is recorded; on macOS the
    # kernel then answers "no such process", although the command ran.
    session = _session(tmp_path)
    runtime = _runtime(session, tmp_path)
    created = subprocess.Popen

    def slow_popen(*args, **kwargs):
        process = created(*args, **kwargs)
        if kwargs.get("start_new_session"):
            time.sleep(0.4)
        return process

    monkeypatch.setattr(subprocess, "Popen", slow_popen)
    done = execute_command("echo ran > marker; echo out", runtime=runtime)
    assert (tmp_path / "marker").exists()
    assert done.ok, done.err
    assert done.data["output"].splitlines() == ["out"]


@posix_only
def test_a_long_output_shows_its_end_and_pages_on_from_the_gap(tmp_path):
    session = _session(tmp_path)
    resources = RuntimeResources(session.session_id)
    runtime = _runtime(session, tmp_path, runtime_resources=resources)
    script = "i=0; while [ $i -lt 3000 ]; do echo line $i; i=$((i+1)); done; echo 2 failed; exit 1"
    result = execute_command(script, runtime=runtime)

    assert result.data["output"].startswith("line 0\n")
    assert result.data["output"].endswith("line 2999\n2 failed\n")
    offset = result.data["next_offset"]
    again = shell_output(result.data["command_id"], runtime=runtime)
    assert again.data["output"] == result.data["output"]
    page = shell_output(result.data["command_id"], offset=offset, runtime=runtime)
    assert page.data["offset"] == offset
    assert page.data["next_offset"] == offset + 8_000
    first = shell_output(result.data["command_id"], offset=0, limit=10, runtime=runtime)
    assert first.data["output"] == "line 0\nlin"
