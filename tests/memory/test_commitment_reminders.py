import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from queue import Empty
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.memory.helpers import Clock, make_service
from tests.memory.test_tools_and_manager import _setup
from tests.model_helpers import use_local_provider
from tests.settings.test_settings import _write
from wright.application.composition.runtime import (
    RuntimeConfig,
    assemble_runtime,
    shutdown_runtime,
)
from wright.application.memory.service import MemoryServiceError
from wright.application.session_runtime.publisher import EventPublisher
from wright.core.paths import user_settings_path
from wright.domain.model.settings import SETTING_SPECS
from wright.domain.policy.memory import due_time
from wright.interfaces.rendering.attach import attach_renderer


def _local(moment):
    return moment.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def test_due_is_local_and_date_means_end_of_day(tmp_path):
    local = datetime(2026, 7, 15, 9, 15)
    assert due_time("2026-07-15T09:15") == local.astimezone(timezone.utc)
    assert due_time("2026-07-15") == local.replace(
        hour=23, minute=59, second=59
    ).astimezone(timezone.utc)
    service = make_service(tmp_path)
    with pytest.raises(MemoryServiceError):
        service.create_commitment("bad date", space_id="global", due="2026-02-30")


def test_reminders_follow_edits_cancel_and_restart(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)

    def create(due):
        return service.create_commitment("original", space_id="global", due=due)

    now = _local(clock())
    later = _local(clock() + timedelta(minutes=1))
    create("")
    create(_local(clock() - timedelta(days=15)))
    for state in ("done", "dismissed"):
        service.update_commitment(create(now).id, status=state)
    service.update_commitment(create(now).id, due="")
    service.forget(create(now).id)
    item = create(now)
    service.update_commitment(item.id, due=later, content="new time")
    send = Mock(return_value=True)
    service.deliver_reminders(["global"], send)
    send.assert_not_called()
    clock.advance(minutes=1)
    service.deliver_reminders(["global"], send)
    assert send.call_args.args[0].content == "new time"
    reopened = make_service(tmp_path, clock=clock)
    reopened.deliver_reminders(["global"], send)
    send.assert_called_once()
    reopened.update_commitment(item.id, due=_local(clock() + timedelta(hours=1)))
    clock.advance(hours=1)
    service.deliver_reminders(["global"], send)
    assert send.call_count == 2


def test_two_sessions_claim_once_and_failed_delivery_retries(tmp_path):
    clock = Clock()
    first, second = (make_service(tmp_path, clock=clock) for _ in range(2))
    item = first.create_commitment("check", space_id="global", due=_local(clock()))
    first.deliver_reminders(["global"], lambda _: False)
    send = Mock(return_value=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(
            pool.map(
                lambda service: service.deliver_reminders(["global"], send),
                (first, second),
            )
        )
    send.assert_called_once_with(item)


def test_only_attached_viewers_receive_current_scope(tmp_path):
    manager, _ = _setup(tmp_path)
    service = manager.service
    publisher = EventPublisher(project_id="project", session_id="session")
    due = _local(service.clock() - timedelta(minutes=1))
    other = service.ensure_repo_space("other")
    topic = service.ensure_personal_space("装修")
    for space in (other.id, topic.id, manager.repo_space_id):
        service.create_commitment("item " + space, space_id=space, due=due)
    manager.poll_reminders(publisher)
    assert not publisher.retained_events()
    renderer = SimpleNamespace(on_system_notice=Mock())
    listener = attach_renderer(publisher, renderer)
    manager.poll_reminders(publisher)
    renderer.on_system_notice.assert_called_once()
    assert manager.repo_space_id in renderer.on_system_notice.call_args.args[0]
    publisher.remove_listener(listener)
    manager.enter_space("装修")
    manager.poll_reminders(publisher)
    _, inbox = publisher.subscribe()
    manager.poll_reminders(publisher)
    event = inbox.get_nowait()
    assert event.type == "system.notice" and "装修" in event.payload["text"]
    manager.poll_reminders(publisher)
    with pytest.raises(Empty):
        inbox.get_nowait()


def test_host_publishes_while_idle_without_agent_turn(tmp_path, monkeypatch):
    for spec in SETTING_SPECS:
        for name in spec.env:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("WRIGHT_AUTO_TITLE", "0")
    monkeypatch.chdir(tmp_path)
    use_local_provider(monkeypatch, models=("m",))
    _write(user_settings_path(), {"llm": {"model": "m"}})
    runtime = assemble_runtime(
        RuntimeConfig(workspace=tmp_path), start_automation=False
    )
    try:
        memory = runtime.agent.memory
        memory.service.create_commitment(
            "release review",
            space_id=memory.repo_space_id,
            due=_local(memory.service.clock() - timedelta(minutes=1)),
        )
        before = list(runtime.session_state.message_records)
        _, inbox = runtime.publisher.subscribe()
        runtime.application_host.start()
        event = inbox.get(timeout=3)
        assert (
            event.type == "system.notice" and "release review" in event.payload["text"]
        )
        assert runtime.session_state.message_records == before
        assert not runtime.application_host.has_active_work()
    finally:
        shutdown_runtime(runtime)


def test_reformatting_the_same_deadline_does_not_repeat(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    due = _local(clock())
    item = service.create_commitment("check", space_id="global", due=due[:16])
    send = Mock(return_value=True)
    service.deliver_reminders(["global"], send)
    service.update_commitment(item.id, due=due, content="check again")
    service.deliver_reminders(["global"], send)
    send.assert_called_once()


def test_stale_claims_and_recovery(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    store = service.store
    now = clock().timestamp()
    item = service.create_commitment("review", space_id="global", due=_local(clock()))
    assert store.claim_reminder(item, "old", now, now + 60)
    assert not store.pending_reminders(["global"], now)
    clock.advance(minutes=1)
    assert store.claim_reminder(item, "new", now + 60, now + 120)
    store.finish_reminder("old", delivered=True)
    store.finish_reminder("new", delivered=False)
    assert store.pending_reminders(["global"], clock().timestamp()) == [item]
    service.update_commitment(item.id, due=_local(clock() + timedelta(days=1)))
    assert not store.claim_reminder(item, "stale", now, now + 60)


def test_cancellation_after_claim_is_rechecked_before_delivery(tmp_path, monkeypatch):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    service.create_commitment("check", space_id="global", due=_local(clock()))
    claim = service.store.claim_reminder

    def cancel(item, *args):
        claimed = claim(item, *args)
        service.update_commitment(item.id, status="dismissed")
        return claimed

    monkeypatch.setattr(service.store, "claim_reminder", cancel)
    send = Mock()
    service.deliver_reminders(["global"], send)
    send.assert_not_called()


def test_no_delivery_to_detached_topic_or_full_queue(tmp_path):
    manager, _ = _setup(tmp_path)
    publisher = EventPublisher(
        project_id="proj", session_id="s", subscriber_queue_max=1
    )
    publisher.add_listener(lambda _: None)
    assert not publisher.has_notice_viewer
    _, inbox = publisher.subscribe()
    due = _local(manager.service.clock() - timedelta(seconds=3))
    space = manager.enter_space("旅行")
    manager.service.create_commitment("train", space_id=space, due=due)
    publisher.publish("system.notice", {"text": "busy"})
    manager.poll_reminders(publisher)
    assert inbox.get_nowait().payload["text"] == "busy"
    manager.leave_space()
    manager.poll_reminders(publisher)
    assert inbox.empty()
    manager.enter_space("旅行")
    manager.poll_reminders(publisher)
    assert "train" in inbox.get_nowait().payload["text"]


def test_relative_deadline_keeps_elapsed_time_on_create_and_update(tmp_path):
    manager, tools = _setup(tmp_path)
    clock = Clock(datetime(2026, 12, 31, 23, 59, 59, 765432, tzinfo=timezone.utc))
    manager.service.clock = clock
    created = tools["commitment_create"].call({"content": "check", "in_minutes": 1})
    assert created.ok
    item = created.data["commitment"]
    assert due_time(item["due"]) == clock() + timedelta(minutes=1)
    clock.advance(seconds=11)
    moved = tools["commitment_update"].call({"id": item["id"], "in_minutes": 2})
    assert moved.ok and due_time(moved.data["commitment"]["due"]) == clock() + timedelta(minutes=2)
    clock.advance(seconds=119, microseconds=999999)
    send = Mock(return_value=True)
    manager.service.deliver_reminders(manager.readable_space_ids, send)
    send.assert_not_called()
    clock.advance(microseconds=1)
    manager.service.deliver_reminders(manager.readable_space_ids, send)
    send.assert_called_once()


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="requires process-local TZ override")
@pytest.mark.parametrize("start, minutes, local", [
    ("2026-03-08T06:30:00+00:00", 60, "2026-03-08T03:30"),
    ("2026-11-01T04:30:00+00:00", 60, "2026-11-01T01:30"),
    ("2026-11-01T05:30:00+00:00", 60, "2026-11-01T01:30"),
])
def test_elapsed_minutes_across_dst_survive_restart(tmp_path, monkeypatch, start, minutes, local):
    try:
        with monkeypatch.context() as env:
            env.setenv("TZ", "America/New_York")
            time.tzset()
            clock = Clock(datetime.fromisoformat(start))
            service = make_service(tmp_path, clock=clock)
            due = service.due_in(minutes)
            assert due.startswith(local)
            item = service.create_commitment("check", space_id="global", due=due, model_checks=True)
            other = make_service(tmp_path, clock=clock)
            assert due_time(other.get_commitment(item.id).due) == clock() + timedelta(minutes=minutes)
            send = Mock(return_value=True)
            clock.advance(minutes=minutes, seconds=-1)
            other.deliver_reminders(["global"], send)
            send.assert_not_called()
            clock.advance(seconds=1)
            other.deliver_reminders(["global"], send)
            send.assert_called_once_with(item)
    finally:
        time.tzset()


@pytest.mark.parametrize("value", [1.5, True])
def test_invalid_minutes_do_not_silently_round_to_a_different_duration(tmp_path, value):
    manager, tools = _setup(tmp_path)
    assert not tools["commitment_create"].call({"content": "check", "in_minutes": value}).ok
    assert not manager.service.list_commitments()


def test_concurrent_model_creates_check_for_duplicates_inside_the_transaction(tmp_path, monkeypatch):
    services = [make_service(tmp_path) for _ in range(2)]
    ready = Barrier(2)

    def synchronized(transaction):
        @contextmanager
        def begin():
            ready.wait(timeout=5)
            with transaction():
                yield
        return begin

    def create(service):
        try:
            return service.create_commitment("check", space_id="global", due="2026-12-20T10:00",
                                             model_checks=True, readable_space_ids=("global",))
        except MemoryServiceError as error:
            assert "already open" in str(error)
            return None

    with monkeypatch.context() as patch:
        for service in services:
            patch.setattr(service.store, "transaction", synchronized(service.store.transaction))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, services))
    saved, = [item for item in results if item]
    assert services[0].list_commitments() == [saved]
    assert len(services[1].changes()) == 1


def test_commitment_feedback_uses_local_time_without_utc_audit_fields(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.service.clock = Clock(datetime(2026, 12, 22, 3, 19, 29).astimezone())
    result = tools["commitment_create"].call({"content": "check nightly build", "in_minutes": 120})
    item = result.data["commitment"]
    assert set(item) == {"id", "space_id", "content", "status", "due"}
    assert result.data["now"].startswith("2026-12-22T03:19:29")
    assert "05:19:29" in result.summary and "local" in result.summary
    update = tools["commitment_update"].call
    cleared = update({"id": item["id"], "due": ""})
    assert cleared.ok and "No reminder" in cleared.summary
    done = update({"id": item["id"], "status": "done", "in_minutes": 30})
    assert done.ok and "No reminder" in done.summary
