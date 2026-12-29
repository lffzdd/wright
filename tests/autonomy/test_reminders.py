"""Schedules that only tell the person something."""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from datetime import datetime

import pytest

from wright.application.scheduling.reminders import deliver_reminders, reminder_text
from wright.application.scheduling.scheduler import JobScheduler
from wright.application.workspace.reminder_api import (
    ReminderProject,
    announce,
    answer,
    waiting,
)
from wright.domain.model.scheduling import TriggerSpec
from wright.infrastructure.persistence.autonomy_store import (
    AutonomyStore,
    AutonomyStoreError,
)

DUE = TriggerSpec("once", run_at=1_000_000_000.0)


class Screen:
    def __init__(self, viewed=True, broken=False):
        self.has_notice_viewer, self.broken, self.shown = viewed, broken, []

    def publish(self, kind, payload, *, require_viewer):
        assert (kind, require_viewer) == ("system.notice", True)
        if self.broken:
            raise RuntimeError("nobody there")
        self.shown.append(payload["text"].split(" · ")[1])


@pytest.fixture
def opened(tmp_path):
    stores = []

    def open_store(session_id="talk"):
        stores.append(AutonomyStore(tmp_path / "tasks.sqlite3", session_id=session_id, workspace_dir=tmp_path))
        return stores[-1]

    yield open_store
    for store in stores:
        store.close()


def _reminder(store, prompt="push the code", trigger=DUE):
    return store.create_job(name=prompt, prompt=prompt, trigger=trigger, action="notify")


def test_it_is_told_once_in_whichever_session_someone_looks_at(opened):
    source, other = opened(), opened("another")
    job = _reminder(source)
    source.materialize_due()
    unseen, seen, later = Screen(viewed=False), Screen(), Screen()
    deliver_reminders(source, unseen)
    deliver_reminders(other, seen)
    deliver_reminders(source, later)
    assert (unseen.shown, seen.shown, later.shown) == ([], ["push the code"], [])
    [run] = source.list_runs(job.id).records
    assert run.status == "completed"


def test_it_stays_due_when_it_could_not_be_shown(opened):
    store = opened()
    _reminder(store, "first")
    _reminder(store, "second")
    store.materialize_due()
    with pytest.raises(RuntimeError):
        deliver_reminders(store, Screen(broken=True))
    screen = Screen()
    deliver_reminders(store, screen)
    assert sorted(screen.shown) == ["first", "second"]


def test_a_repeated_one_that_nobody_saw_comes_once(opened):
    store = opened()
    _reminder(store, "stand up", TriggerSpec("interval", every_seconds=60, start_at=1.0))
    for now in (100.0, 200.0, 300.0):
        store.materialize_due(now=now)
    screen = Screen()
    deliver_reminders(store, screen)
    assert screen.shown == ["stand up"]


def test_no_agent_works_on_it_and_it_takes_no_place(opened):
    store = opened()
    _reminder(store)
    store.create_job(name="here", prompt="look", trigger=DUE, action="here")
    work = store.create_job(name="work", prompt="check the docs", trigger=DUE)
    scheduler = JobScheduler(store, queue.Queue())
    store.materialize_due()
    assert scheduler.claim_next_run().job_id == work.id
    assert scheduler.claim_next_run() is None
    assert scheduler.count_active_runs() == 1


def test_a_conversation_is_no_reason_to_keep_a_host_running(opened):
    store = opened()
    store.create_job(name="here", prompt="look", trigger=DUE, action="here")
    assert not store.has_active_job() and store.sources_with_work() == ()
    _reminder(store)
    assert store.has_active_job() and store.sources_with_work() == ("talk",)


def test_the_text_says_when_it_was_due():
    class Run:
        scheduled_for = datetime(2026, 5, 4, 15, 0).timestamp()
        prompt = "push\nthe code"

    assert reminder_text(Run, datetime(2026, 5, 4, 15, 1)) == "⏰ 15:00 · push the code"
    assert reminder_text(Run, datetime(2026, 5, 5, 9, 0)) == "⏰ 2026-05-04 15:00 · push the code"


def test_what_it_does_can_be_changed_but_not_moved_into_no_conversation(opened):
    store = opened()
    job = _reminder(store)
    assert store.update_job(job.id, action="here").job.action == "here"
    assert store.update_job(job.id, prompt="only the text").job.action == "here"
    page = _reminder(opened("project"))
    with pytest.raises(AutonomyStoreError, match="not made in a conversation"):
        store.update_job(page.id, action="here")
    with pytest.raises(AutonomyStoreError, match="action must be"):
        store.create_job(name="x", prompt="x", trigger=DUE, action="shout")


def test_the_end_of_a_conversation_ends_what_would_go_on_in_it(opened):
    talk, page = opened(), opened("project")
    here = talk.create_job(name="here", prompt="look", trigger=DUE, action="here")
    told, work = _reminder(talk), talk.create_job(name="work", prompt="check", trigger=DUE)
    assert page.end_conversation("talk", "deleted") == 1
    assert [page.get_job(item.id).status for item in (here, told, work)] == ["cancelled", "active", "active"]


def test_schedules_of_an_older_version_still_work_in_new_conversations(tmp_path, opened):
    store = opened()
    job = store.create_job(name="old", prompt="check", trigger=DUE)
    store.close()
    database = sqlite3.connect(tmp_path / "tasks.sqlite3")
    database.execute("ALTER TABLE automations DROP COLUMN action")
    database.execute("PRAGMA user_version = 7")
    database.commit()
    database.close()
    assert opened().get_job(job.id).action == "new"


# On a page, a phone and the desktop app ----------------------------------


def _project(tmp_path):
    return ReminderProject("p", "shop", tmp_path)


def test_it_waits_until_someone_answers_it(opened, tmp_path):
    store = opened("another")
    _reminder(store)
    store.materialize_due()
    [row] = waiting(lambda _root: opened(), [_project(tmp_path)])
    assert (row["text"], row["project_id"], row["session_id"], row["due_at"]) == ("push the code", "p", "another", 1_000_000_000.0)
    assert waiting(lambda _root: opened(), [_project(tmp_path)]) == [row]
    assert answer(lambda _root: opened(), tmp_path, row["run_id"])
    assert not answer(lambda _root: opened(), tmp_path, row["run_id"])
    assert waiting(lambda _root: opened(), [_project(tmp_path)]) == []


def test_later_tells_it_again_then_and_keeps_when_it_was_meant_for(opened):
    store = opened()
    _reminder(store)
    store.materialize_due()
    [run] = store.announce_reminders("phone")
    now = time.time()
    assert store.answer_reminder(run.id, again_at=now + 600)
    assert store.waiting_reminders(now=now + 599) == []
    [again] = store.waiting_reminders(now=now + 600)
    assert again.trigger_payload["scheduled_for"] == 1_000_000_000.0
    assert [item.id for item in store.announce_reminders("phone", now=now + 600)] == [run.id]


def test_later_cannot_be_in_the_past(opened, tmp_path):
    with pytest.raises(ValueError, match="future"):
        answer(lambda _root: opened(), tmp_path, "run", again_at=1.0)


def test_each_channel_is_told_once_also_after_a_restart(opened):
    store = opened()
    _reminder(store)
    store.materialize_due()
    assert len(store.announce_reminders("phone")) == 1
    restarted = opened("elsewhere")
    assert restarted.announce_reminders("phone") == []
    assert len(restarted.announce_reminders("desktop")) == 1


def test_a_phone_hears_of_what_only_a_terminal_showed_but_not_of_what_was_answered(opened):
    store = opened()
    _reminder(store, "in a terminal")
    store.materialize_due()
    deliver_reminders(store, Screen())
    assert [run.prompt for run in store.announce_reminders("phone")] == ["in a terminal"]
    _reminder(store, "on the page")
    store.materialize_due()
    [run] = store.waiting_reminders()
    store.answer_reminder(run.id)
    assert store.announce_reminders("phone") == []


def test_a_repeated_one_that_was_not_answered_is_told_again_at_its_next_time(opened):
    store = opened()
    _reminder(store, "stand up", TriggerSpec("interval", every_seconds=60, start_at=100.0))
    store.materialize_due(now=100.0)
    [first] = store.announce_reminders("phone", now=100.0)
    store.materialize_due(now=160.0)
    [second] = store.announce_reminders("phone", now=160.0)
    assert (second.id, second.scheduled_for, second.trigger_payload["scheduled_for"]) == (first.id, 160.0, 160.0)


def test_work_that_waits_is_no_reminder_and_cannot_be_answered_as_one(opened):
    store = opened()
    store.create_job(name="docs", prompt="check the docs", trigger=DUE, action="new")
    [run_id] = store.materialize_due()
    assert store.waiting_reminders() == store.announce_reminders("phone") == []
    assert not store.answer_reminder(run_id)
    assert store.get_run(run_id).status == "queued"


def test_two_channels_that_ask_at_once_do_not_forget_each_other(opened):
    store, other = opened(), opened("elsewhere")
    _reminder(store)
    store.materialize_due()
    barrier = threading.Barrier(2)
    told: dict[str, int] = {}

    def ask(source, channel):
        barrier.wait()
        told[channel] = len(source.announce_reminders(channel))

    threads = [threading.Thread(target=ask, args=pair) for pair in ((store, "phone"), (other, "desktop"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert told == {"phone": 1, "desktop": 1}
    assert store.announce_reminders("phone") == other.announce_reminders("desktop") == []


def test_an_answer_to_what_was_put_off_since_does_not_cancel_the_next_time(opened):
    store = opened()
    _reminder(store)
    store.materialize_due()
    [run] = store.waiting_reminders()
    now = time.time()
    assert store.answer_reminder(run.id, told_at=run.scheduled_for, again_at=now + 600)
    assert not store.answer_reminder(run.id, told_at=run.scheduled_for)
    assert len(store.waiting_reminders(now=now + 600)) == 1


def test_many_that_nobody_answers_do_not_hide_the_newer_ones(opened):
    store = opened()
    for number in range(25):
        _reminder(store, f"number {number}")
    store.materialize_due()
    assert len(store.waiting_reminders()) == 25
    assert len(store.announce_reminders("phone")) + len(store.announce_reminders("phone")) == 25


def test_a_repeated_one_that_was_put_off_keeps_the_time_the_person_chose(opened):
    store = opened()
    _reminder(store, "stand up", TriggerSpec("interval", every_seconds=60, start_at=100.0))
    store.materialize_due(now=100.0)
    [run] = store.waiting_reminders(now=100.0)
    store.answer_reminder(run.id, again_at=700.0)
    store.materialize_due(now=160.0)
    assert store.waiting_reminders(now=699.0) == []
    assert [item.id for item in store.waiting_reminders(now=700.0)] == [run.id]


def test_a_broken_project_does_not_keep_the_others_from_telling(opened, tmp_path):
    store = opened()
    _reminder(store)
    store.materialize_due()

    def open_store(root):
        if root == tmp_path / "broken":
            raise sqlite3.DatabaseError("file is not a database")
        return opened()

    projects = [ReminderProject("b", "broken", tmp_path / "broken"), _project(tmp_path)]
    assert len(waiting(open_store, projects)) == len(announce(open_store, projects, "phone")) == 1
