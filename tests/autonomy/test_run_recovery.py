"""Delivery identity and retry eligibility must survive a database reopen."""

import sqlite3
from contextlib import closing

import pytest

from tests.autonomy.test_store import _store
from wright.domain.model.scheduling import TriggerSpec


def _job(store, trigger=None, **opts):
    return store.create_job(
        name="daily",
        prompt="hello",
        trigger=trigger or TriggerSpec("interval", every_seconds=10, start_at=10),
        now=0,
        **opts,
    )


def _reopen(store, tmp_path):
    store.close()
    return _store(tmp_path)


def test_conversation_retry_survives_reopen_and_respects_delay(tmp_path):
    store = _store(tmp_path)
    job = _job(store, action="here", recovery_policy="retry", max_retries=1, retry_delay_seconds=1)
    (run_id,) = store.due_here(now=10)
    store.start_here(run_id, now=10)
    store.finish_here(run_id, status="failed", now=11)
    store = _reopen(store, tmp_path)
    store.recover_here()
    assert not store.claim_next_run(now=100)
    assert not store.due_here(now=11)
    assert store.start_here(run_id, now=11) is None
    assert store.due_here(now=12) == [run_id]
    assert store.start_here(run_id, now=12).attempt == 2
    assert store.finish_here(run_id, status="failed", now=13).status == "failed"
    assert store.get_job(job.id).next_run_at == 23


def test_action_switch_during_run(tmp_path):
    store = _store(tmp_path)
    job = _job(store)
    (run_id,) = store.materialize_due(now=10)
    store.claim_next_run(now=10)
    store.start_run(run_id, now=10)
    store.update_job(job.id, action="notify", now=11)
    store = _reopen(store, tmp_path)
    store.recover_interrupted(now=20)
    store.recover_here()
    store.materialize_due(now=100)
    assert store.get_run(run_id).status == "unknown"
    assert store.get_run(run_id).action == "new"
    assert len(store.waiting_reminders(now=100)) == 1


def test_web_change_returning_to_the_same_content_is_a_new_occurrence(tmp_path):
    store = _store(tmp_path)
    job = _job(store, TriggerSpec("web_change", url="https://example.org", every_seconds=10))
    runs = set()
    for n, value in enumerate("ABAB"):
        run_id = store.record_web_probe(job.id, {"sha256": value}, now=n * 10)
        if n == 0:
            assert run_id is None
            continue
        assert run_id and run_id not in runs
        runs.add(run_id)
        assert store.claim_next_run(now=n * 10).id == run_id
        store.start_run(run_id, now=n * 10)
        store.finish_run(run_id, status="completed", now=n * 10)
        store = _reopen(store, tmp_path)


def test_delete_after_recreate_triggers_again(tmp_path):
    store = _store(tmp_path)
    file = store.workspace_dir / "x"
    file.write_text("test")
    _job(store, TriggerSpec("file_change", path="x"))
    runs = set()
    for n, value in enumerate(["", "new", ""]):
        if value:
            file.write_text(value)
        else:
            file.unlink()
        (run_id,) = store.materialize_due(now=n)
        assert run_id not in runs
        runs.add(run_id)
        assert store.claim_next_run(now=n).id == run_id
        store.start_run(run_id, now=n)
        store.finish_run(run_id, status="completed", now=n)


@pytest.mark.parametrize("confirmed", [True, False])
def test_recovery_does_not_repeat_a_tool_after_it_started(tmp_path, confirmed):
    store = _store(tmp_path)
    _job(store, recovery_policy="retry", max_retries=2, retry_delay_seconds=3600)
    (run_id,) = store.materialize_due(now=10)
    store.claim_next_run(now=10)
    store.start_run(run_id, now=10)
    store.record_tool_intent(
        run_id=run_id,
        call_id="c",
        tool_name="read",
        arguments={},
        permission={},
        environment={},
    )
    store.mark_tool_started(run_id, "c")
    if confirmed:
        store.record_tool_result(run_id, "c", {}, status="succeeded")
    store = _reopen(store, tmp_path)
    (recovered,) = store.recover_interrupted(now=20)
    assert store.claim_next_run(now=4000) is None
    assert recovered.status == "unknown"


def test_recover_after_cancel(tmp_path):
    store = _store(tmp_path)
    job = _job(store, recovery_policy="retry", max_retries=1, retry_delay_seconds=3600)
    (run_id,) = store.materialize_due(now=10)
    store.claim_next_run(now=10)
    store.start_run(run_id, now=10)
    store.cancel_job(job.id, "stop")
    store = _reopen(store, tmp_path)
    (recovered,) = store.recover_interrupted(now=11)
    assert recovered.status == "cancelled"
    assert store.claim_next_run(now=5000) is None


def test_ending_conversation_only_cancels_its_own_deliveries(tmp_path):
    store = _store(tmp_path)
    here = _job(store, action="here")
    other = _job(store)
    store.materialize_due(now=10)
    (here_id,) = store.due_here(now=10)
    run = store.claim_next_run(now=10)
    store.update_job(here.id, action="new")
    store.update_job(other.id, action="here")
    store.end_conversation(store.session_id, "deleted")
    assert store.get_run(here_id).status == "cancelled"
    assert store.get_run(run.id).status == "dispatched"
    assert store.get_job(here.id).status == "active"
    assert store.get_job(other.id).status == "cancelled"


def test_here_retry_never_replays_a_turn_that_used_tools(tmp_path):
    store = _store(tmp_path)
    _job(store, action="here", recovery_policy="retry", max_retries=1)
    (run_id,) = store.due_here(now=10)
    store.start_here(run_id, now=10)
    assert store.finish_here(run_id, status="failed", used_tools=True, now=11).status == "failed"
    assert store.due_here(now=20) == []
    (next_id,) = store.due_here(now=21)
    assert next_id != run_id


def test_migrate_existing_runs_and_do_not_guess_previous_tool_use(tmp_path):
    store = _store(tmp_path)
    job = _job(store, action="here", recovery_policy="retry", max_retries=1)
    (run_id,) = store.due_here(now=10)
    store.start_here(run_id, now=10)
    store.finish_here(run_id, status="failed", now=11)
    notice = _job(store, action="notify")
    store.materialize_due(now=11)
    path = store.path
    store.close()
    with closing(sqlite3.connect(path)) as database:
        for column in ("action", "prompt", "automation_name", "recovery_policy", "retry_delay_seconds"):
            database.execute(f"ALTER TABLE durable_runs DROP COLUMN {column}")
        database.execute("PRAGMA user_version = 8")
        database.commit()
    with closing(_store(tmp_path)) as reopened:
        assert reopened.get_run(run_id).status == "failed"
        assert reopened.get_run(run_id).job_id == job.id
        reopened.update_job(notice.id, action="new", prompt="edited", now=12)
        (waiting,) = reopened.waiting_reminders(now=12)
        assert waiting.action == "notify" and waiting.prompt == notice.prompt
        assert reopened.claim_next_run(now=12) is None
