"""Ownership during directory waits, worktree moves and process shutdown."""

import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

import pytest

from tests.autonomy.test_store import _store
from tests.shared_sessions.test_joined import say, until
from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from wright.application.composition.stores import run_conversations
from wright.application.execution.directory import DirectoryExecutionCoordinator
from wright.domain.model.scheduling import TriggerSpec
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.persistence.directory_turns import FileDirectoryTurns
from wright.interfaces.interaction import InteractionHub

directory = directory_fixture
model = model_fixture


def _scheduled(store, *, run_at=0):
    return store.create_job(name="daily", prompt="hello", trigger=TriggerSpec("once", run_at=run_at), now=0)


def _finished(store, job):
    until(lambda: store.list_runs(job.id).records)
    (run,) = store.list_runs(job.id).records
    until(lambda: store.get_run(run.id).terminal)
    return store.get_run(run.id)


def test_closing_source_session_does_not_cancel_a_queued_automation(directory):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    runtime = opened.service.runtime
    store = runtime.autonomy_store
    lock = directory.coordinator.acquire(
        runtime.project_context.execution_root,
        kind="turn",
        holder_id="other",
        session_id="other",
        label="session other",
    )
    try:
        job = _scheduled(store)
        until(lambda: directory.coordinator.describe(opened.execution_root)["queue"])
        run_id = store.list_runs(job.id).records[0].id
        assert store.get_run(run_id).status == "dispatched"
        directory.close(opened.session_id)
    finally:
        lock.release()
    until(lambda: store.get_run(run_id).terminal)
    run = store.get_run(run_id)
    assert runtime.application_host.state == "running"
    assert run.status == "completed", (run.status, run.cancel_reason, run.error)


def test_cancel_during_launch(directory, monkeypatch):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    runtime = opened.service.runtime
    store = runtime.autonomy_store
    start = store.start_run

    def racing(run_id, **kw):
        assert store.cancel_run(run_id, "cancel at launch").changed
        return start(run_id, **kw)

    monkeypatch.setattr(store, "start_run", racing)
    job = _scheduled(store)
    assert _finished(store, job).status == "cancelled"
    opened.service.submit("hello", "after")
    until(lambda: opened.service.command_status("after")["status"] == "completed")
    assert not directory.coordinator.occupied(opened.execution_root)


def test_second_service_start_does_not_recover_a_live_turn(directory, model):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    service = opened.service
    # Leave a durably accepted message behind as after a process loss.
    store = service.runtime.autonomy_store
    sid = opened.session_id
    service.runtime.agent.checkpoint()
    store.accept_command(
        "session:" + sid,
        "t1",
        {"command": "turn.submit", "prompt": "slow", "attachment_ids": []},
    )
    directory.close(sid)
    opened = directory.open(resume=sid, interaction_broker=InteractionHub())
    service = opened.service
    until(lambda: service.command_status("t1")["status"] == "running")
    service.start()  # REPL.run or TUI.on_mount on the already opened service
    try:
        assert service.command_status("t1")["status"] == "running"
    finally:
        model.release.set()
    until(lambda: service.command_status("t1")["status"] == "completed")


@pytest.mark.parametrize("cancel", ["cancel_queued", "stop_all", "stop_current"])
def test_cancel_then_restart(directory, tmp_path, monkeypatch, cancel):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    service = opened.service
    runtime = service.runtime
    store = runtime.autonomy_store
    lock = directory.coordinator.acquire(
        runtime.project_context.execution_root,
        kind="turn",
        holder_id="other",
        session_id="other",
        label="session other",
    )
    gate = threading.Event()
    release = threading.Event()
    drop = directory.coordinator._drop_waiter

    def stalled(*args):
        gate.set()
        release.wait(5)
        return drop(*args)

    monkeypatch.setattr(directory.coordinator, "_drop_waiter", stalled)
    try:
        service.submit("hello", "target")
        until(lambda: directory.coordinator.describe(opened.execution_root)["queue"])
        response = (
            service.cancel_queued("stop", "target")
            if cancel == "cancel_queued"
            else getattr(service, cancel)("stop")
        )
        assert response["type"] == "command.accepted"
        assert gate.wait(2)
        # Freeze committed SQLite state at this instant. Recover the copy without a live worker.
        with (
            closing(sqlite3.connect(store.path)) as src,
            closing(sqlite3.connect(tmp_path / "tasks.sqlite3")) as dst,
        ):
            src.backup(dst)
        cut = _store(tmp_path)
        scope = "session:" + opened.session_id
        assert cut.get_command(scope, "stop")["status"] == "completed"
        recovered = [run["command_id"] for run in cut.recover_commands(scope)]
        assert "target" not in recovered
        assert cut.get_command(scope, "target")["status"] == "cancelled"
        cut.close()
    finally:
        release.set()
        lock.release()


def test_unreadable_queue(tmp_path, monkeypatch):
    root = str(tmp_path.resolve())
    turns = FileDirectoryTurns(tmp_path / "q")
    first = turns.enter(root, "session a")
    read = Path.read_text

    def unavailable(path, *args, **kw):
        if path.parent == turns.directory and path.suffix == ".json":
            raise OSError("temporary read failure")
        return read(path, *args, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", unavailable)
        with pytest.raises(OSError, match="temporary read failure"):
            turns.enter(root, "session b")
    second = turns.enter(root, "session b")
    assert second.blocked_by().label == "session a"
    first.leave()
    assert second.blocked_by() is None
    second.leave()


def test_moving_session_does_not_move_its_background_jobs(directory, monkeypatch):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    say(opened, "hello")
    sid = opened.session_id
    old = opened.runtime.autonomy_store
    # Keep the original scheduler from winning the race while the second one polls.
    original_claim = old.claim_next_run
    monkeypatch.setattr(old, "claim_next_run", lambda **kwargs: None)
    job = _scheduled(old, run_at=4_000_000_000)
    directory.move(sid, "worktree")
    moved = directory.open(resume=sid, interaction_broker=InteractionHub())
    store = moved.runtime.autonomy_store
    assert old.path == store.path and old.workspace_dir != store.workspace_dir
    run_id = old.run_job_now(job.id)
    assert store.claim_next_run() is None
    assert old.get_run(run_id).status == "queued"
    monkeypatch.setattr(old, "claim_next_run", original_claim)
    opened.runtime.services.job_scheduler.notify_changed()
    until(lambda: old.get_run(run_id).terminal)
    assert store.get_run(run_id).status == "completed", store.get_run(run_id).error
    actual = run_conversations(directory.project_root).load(run_id).workspace_dir
    assert str(actual) == job.workspace_dir, (job.workspace_dir, str(actual))


def test_second_host_cannot_recover_a_live_job(directory, model):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    say(opened, "hello")
    store = opened.runtime.autonomy_store
    job = store.create_job(name="job", prompt="slow", trigger=TriggerSpec("once", run_at=4000000000))
    sid = opened.session_id
    directory.move(sid, "worktree")
    run_id = store.run_job_now(job.id)
    try:
        until(lambda: store.get_run(run_id).status == "running")
        directory.open(resume=sid, interaction_broker=InteractionHub())
        assert store.get_run(run_id).status == "running", (
            store.get_run(run_id).status,
            store.get_run(run_id).error,
        )
    finally:
        model.release.set()


def test_join_while_parent_waits_in_other_process(tmp_path):
    root = str(tmp_path.resolve())
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """from pathlib import Path
import sys
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.persistence.directory_turns import FileDirectoryTurns
turns = FileDirectoryTurns(Path(sys.argv[1]) / 'turns')
ticket = turns.enter(sys.argv[1], 'session external')
assert ticket.blocked_by() is None
print('held', flush=True)
input()
ticket.leave()
""",
            root,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    coordinator = DirectoryExecutionCoordinator(FileDirectoryTurns(tmp_path / "turns"))
    queued = threading.Event()
    granted = []

    def parent():
        lease = coordinator.acquire(
            root,
            kind="turn",
            session_id="main",
            holder_id="m",
            label="session main",
            on_queued=lambda _: queued.set(),
        )
        granted.append("parent")
        lease.release()

    def child():
        lease = coordinator.join(
            root,
            beside="main",
            kind="subagent",
            session_id="child",
            holder_id="c",
            label="subagent c",
        )
        granted.append("child")
        lease.release()

    first = threading.Thread(target=parent, daemon=True)
    second = threading.Thread(target=child, daemon=True)
    try:
        assert proc.stdout.readline().strip() == "held"
        first.start()
        assert queued.wait(3)
        second.start()
        until(lambda: coordinator.waiting_reason("child") or granted)
        assert proc.poll() is None
        assert granted == [], granted.copy()
    finally:
        proc.communicate("\n", timeout=4)
        if first.ident:
            first.join(2)
        if second.ident:
            second.join(2)
    assert granted == ["parent", "child"]


def test_opening_another_directory_cannot_duplicate_a_running_attempt(directory, model, monkeypatch):
    """The offline model holds the first attempt open with no tool calls."""
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    say(opened, "hello")
    store = opened.runtime.autonomy_store
    sid = opened.session_id
    job = store.create_job(
        name="job",
        prompt="slow audit",
        trigger=TriggerSpec("once", run_at=4000000000),
        recovery_policy="retry",
        max_retries=1,
        retry_delay_seconds=0,
    )
    directory.move(sid, "worktree")
    calls = []
    original = type(model).__call__

    def observe(self, messages, **kwargs):
        if "slow audit" in str(messages[-1].get("content")):
            calls.append(threading.get_ident())
        yield from original(self, messages, **kwargs)

    monkeypatch.setattr(type(model), "__call__", observe)
    run_id = store.run_job_now(job.id)
    try:
        until(lambda: len(calls) == 1)
        first = store.get_run(run_id)
        moved = directory.open(resume=sid, interaction_broker=InteractionHub())
        assert moved.runtime.autonomy_store.claim_next_run() is None
        second = store.get_run(run_id)
        assert second.attempt == first.attempt == 1
        assert second.owner_id == first.owner_id
        assert second.status == "running"
        assert len(calls) == 1
    finally:
        model.release.set()


def test_host_waits_for_launch_before_releasing_store(directory, monkeypatch):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    host = opened.runtime.application_host
    entered, release = threading.Event(), threading.Event()

    def blocked_start():
        entered.set()
        assert release.wait(5)
        return []

    monkeypatch.setattr(host.mcp_manager, "start", blocked_start)
    job = _scheduled(host.store)
    try:
        assert entered.wait(3)
        run = host.store.list_runs(job.id).records[0]
        assert host.close(grace_seconds=0) is False
        assert not host.store.closed
    finally:
        release.set()
    assert host._closed.wait(3)
    assert not directory.coordinator.occupied(opened.execution_root)
    with closing(
        AutonomyStore(
            host.store.path,
            session_id=run.session_id,
            workspace_dir=opened.execution_root,
        )
    ) as reopened:
        assert reopened.get_run(run.id).status == "dispatched"
        (recovered,) = reopened.recover_interrupted()
        assert recovered.id == run.id and recovered.status == "queued" and recovered.attempt == 0


def test_deleting_continued_run_keeps_original_worktree(directory):
    source = directory.open(environment="worktree", interaction_broker=InteractionHub())
    say(source, "hello")
    store = source.runtime.autonomy_store
    job = _scheduled(store)
    run = _finished(store, job)
    assert directory.can_open_run(run.id)
    assert run.status == "completed", run.error
    continued = directory.open(resume=run.id, interaction_broker=InteractionHub())
    assert continued.execution_root == source.execution_root
    directory.close(source.session_id)
    directory.delete(run.id)
    assert source.execution_root.is_dir()
    assert (
        directory.open(resume=source.session_id, interaction_broker=InteractionHub()).execution_root
        == source.execution_root
    )


def test_queue_read_error_ends_the_turn_and_session_can_continue(directory, monkeypatch):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    service = opened.service

    def unavailable(*args, **kwargs):
        raise OSError("queue unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(directory.coordinator, "acquire", unavailable)
        service.submit("hello", "first")
        until(lambda: service.command_status("first")["status"] == "failed")
        assert opened.runtime.agent_idle.is_set()
    service.submit("hello", "second")
    until(lambda: service.command_status("second")["status"] == "completed")


def test_damaged_queue_does_not_reassign_an_occupied_directory(tmp_path):
    turns = FileDirectoryTurns(tmp_path / "turns")
    root = str(tmp_path.resolve())
    first = turns.enter(root, "session first")
    assert first.blocked_by() is None
    turns._path(root).write_text("not json")
    try:
        with pytest.raises(OSError):
            turns.enter(root, "session second")
    finally:
        first.leave()
    second = turns.enter(root, "session second")
    assert second.blocked_by() is None
    second.leave()


def test_consumer_that_loses_the_claim_is_idle_again(directory, monkeypatch):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    runtime = opened.runtime
    claimed = threading.Event()
    store = runtime.autonomy_store

    def lost(scope, command_id, consumer_id):
        store.cancel_command(scope, command_id, reason="cancelled before claim")
        claimed.set()
        return None

    monkeypatch.setattr(store, "claim_command", lost)
    opened.service.submit("hello", "target")
    assert claimed.wait(3)
    # The next item puts a barrier behind the unclaimed command.
    barrier = threading.Event()
    process = opened.service._event_processor

    def seen(rt, kind, payload):
        if kind == "BARRIER":
            barrier.set()
            return False
        return process(rt, kind, payload)

    monkeypatch.setattr(opened.service, "_event_processor", seen)
    runtime.event_queue.put(("BARRIER", None))
    assert barrier.wait(3)
    assert not opened.service.busy


def test_failed_queue_notification_leaves_no_waiter(tmp_path):
    coordinator = DirectoryExecutionCoordinator(FileDirectoryTurns(tmp_path / "turns"))
    holder = coordinator.acquire(tmp_path, kind="turn", session_id="a", holder_id="a", label="session a")

    def unavailable(reason):
        raise RuntimeError("disconnected")

    try:
        with pytest.raises(RuntimeError, match="disconnected"):
            coordinator.acquire(
                tmp_path,
                kind="turn",
                session_id="b",
                holder_id="b",
                label="session b",
                on_queued=unavailable,
            )
    finally:
        holder.release()
    assert not coordinator.occupied(tmp_path)
    assert coordinator.waiting_reason("b") is None


def test_mcp_start_failure_ends_dispatch_without_a_worker_attempt(directory, monkeypatch):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    host = opened.runtime.application_host

    def unavailable():
        raise OSError("server unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(host.mcp_manager, "start", unavailable)
        failed = _finished(host.store, _scheduled(host.store))
        assert failed.status == "failed" and failed.attempt == 0
        assert failed.started_at is None
        assert "server unavailable" in failed.error
    assert _finished(host.store, _scheduled(host.store)).status == "completed"
