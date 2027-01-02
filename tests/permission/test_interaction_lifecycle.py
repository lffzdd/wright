"""Crash and cancellation boundaries of interactive approvals."""

import threading
from pathlib import Path

import pytest

from tests.shared_sessions.test_joined import until
from tests.test_session_service import _durable_runtime
from wright.application.composition.runtime import _bind_interaction_persistence
from wright.application.permission.checkpoint import SessionCheckpoint
from wright.application.permission.service import PermissionService
from wright.application.session.service import SessionService
from wright.domain.model.session import Session
from wright.infrastructure import permission_transaction
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.persistence.session.repository import FileSessionRepository


@pytest.fixture
def runtime(tmp_path):
    runtime = _durable_runtime(tmp_path)
    runtime.session_state.active_run = lambda: None
    _bind_interaction_persistence(
        runtime.interaction_broker,
        runtime.session_state,
        runtime.autonomy_store,
        lambda: runtime.publisher,
    )
    yield runtime
    runtime.interaction_broker.close()
    runtime.autonomy_store.close()


def _ask(broker, answers):
    thread = threading.Thread(target=lambda: answers.append(broker.request("permission", {})), daemon=True)
    thread.start()
    return thread


def test_close_during_failed_commit_denies_and_wakes_the_waiter(runtime):
    broker = runtime.interaction_broker
    entered, release = threading.Event(), threading.Event()

    def fail(*args):
        entered.set()
        assert release.wait(5)
        raise OSError("write failed")

    broker.set_persistence(lambda *args: None, fail)
    answers = []
    asker = _ask(broker, answers)
    until(broker.has_pending)
    resolver = threading.Thread(target=broker.resolve, args=(broker.snapshot()[0]["request_id"], "allow_once"))
    resolver.start()
    try:
        assert entered.wait(3)
        broker.close()
    finally:
        release.set()
        resolver.join(3)
        asker.join(3)
    assert not broker.has_pending()
    assert not asker.is_alive()
    assert answers == ["deny"]


def test_cancel_during_insert_cannot_leave_a_pending_row_or_stale_prompt(runtime, monkeypatch):
    store, broker = runtime.autonomy_store, runtime.interaction_broker
    record = store.record_interaction

    def cancel_then_insert(*args, **kwargs):
        broker.cancel_pending()
        record(*args, **kwargs)

    monkeypatch.setattr(store, "record_interaction", cancel_then_insert)
    assert broker.request("permission", {}) == "deny"
    kinds = [event.type for event in runtime.publisher.retained_events() if event.type.startswith("interaction.")]
    (row,) = store.list_interactions("session:session")
    assert row["status"] == "cancelled"
    assert kinds == ["interaction.resolved"]


@pytest.mark.parametrize("failure", ["after_rename", "cleanup"])
def test_committed_mode_survives_journal_io_failure(tmp_path, monkeypatch, failure):
    repo = FileSessionRepository(tmp_path / "sessions")
    state = Session.create("test", tmp_path)
    service = PermissionService(FilePermissionRepository(tmp_path))
    service.snapshot(state)
    service.bind_checkpoint(state.session_id, SessionCheckpoint(repo, state))
    service.set_modes(state, permission_mode="default")
    journal = permission_transaction.journal_directory()
    unlink, write_log = Path.unlink, permission_transaction._write_log
    injected = []

    def busy(path, *args, **kwargs):
        if path.parent == journal and path.suffix == ".json":
            injected.append(path)
            raise OSError("cleanup failed")
        return unlink(path, *args, **kwargs)

    def written(path, data):
        write_log(path, data)
        if data["state"] == "COMMITTED":
            injected.append(path)
            raise OSError("error after commit marker replacement")

    with monkeypatch.context() as patch:
        if failure == "cleanup":
            patch.setattr(Path, "unlink", busy)
        else:
            patch.setattr(permission_transaction, "_write_log", written)
        service.set_modes(state, permission_mode="plan")
    assert injected
    assert state.authorization.permission_mode == "plan"
    assert repo.load(state.session_id).authorization.permission_mode == "plan"
    assert not list(journal.glob("*.json"))


@pytest.mark.parametrize("operation", ["respond_interaction", "cancel_queued"])
def test_duplicate_rejection_stays_rejected(runtime, operation):
    service = SessionService(runtime, shutdown=lambda _: None)
    args = ("reply", "gone", "deny") if operation == "respond_interaction" else ("cancel", "gone")
    for _ in range(2):
        assert getattr(service, operation)(*args)["type"] == "command.rejected"


def test_one_answer_does_not_clear_the_other_wait(runtime):
    broker = runtime.interaction_broker
    answers = []
    threads = [_ask(broker, answers) for _ in range(2)]

    def execution():
        return [
            e.payload["execution"]
            for e in runtime.publisher.retained_events()
            if e.type == "session.status_changed"
        ][-1]

    try:
        until(lambda: len(broker.snapshot()) == 2)
        first, second = broker.snapshot()
        assert broker.resolve(first["request_id"], "deny")
        assert execution() == "waiting_for_input"
        assert broker.resolve(second["request_id"], "deny")
        assert execution() == "running"
    finally:
        broker.close()
        for thread in threads:
            thread.join(2)
    assert answers == ["deny", "deny"]


def test_answer_cannot_override_a_durably_cancelled_request(runtime):
    broker = runtime.interaction_broker
    answers = []
    asker = _ask(broker, answers)
    until(broker.has_pending)
    request_id = broker.snapshot()[0]["request_id"]
    assert runtime.autonomy_store.terminate_pending_interactions("session:session", reason="closed") == 1
    assert not broker.resolve(request_id, "allow_once")
    asker.join(2)
    assert answers == ["deny"]
    resolved = [e for e in runtime.publisher.retained_events() if e.type == "interaction.resolved"]
    assert [e.payload["status"] for e in resolved] == ["cancelled"]


def test_rejected_answer_stays_rejected_without_a_durable_store(runtime):
    store = runtime.autonomy_store
    runtime.autonomy_store = None
    try:
        service = SessionService(runtime, shutdown=lambda _: None)
        for _ in range(2):
            assert service.respond_interaction("reply", "gone", "deny")["type"] == "command.rejected"
    finally:
        runtime.autonomy_store = store
