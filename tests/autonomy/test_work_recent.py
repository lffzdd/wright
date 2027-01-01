"""What the front page of a work tells about its scheduled runs."""

import argparse
from contextlib import closing

import pytest

from tests.autonomy.test_run_conversations import _Replies, runs  # noqa: F401
from tests.responses import response
from wright.application.composition import work_recent
from wright.application.composition.run_refusals import was_refused
from wright.application.models.selection import client_for_work
from wright.application.session.directory import SessionDirectory
from wright.application.workspace.schedule_api import LatestRuns, ScheduleApiError
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.model.tool import ToolResult
from wright.domain.prompt import question_in
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.tools import tools


def _only(workspace):
    [row] = work_recent.recent_of_works(workspace)["schedules"]
    return row["work"], row["run"]["status"], row["run"]["openable"], row["run"]["refused"]


def test_a_run_that_failed_says_why(runs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work_recent, "open_autonomy_store", lambda _root, _source: _Shared(runs.store))
    runs(_Replies(RuntimeError("no connection")))
    [row] = work_recent.recent_of_works(runs.workspace)["schedules"]
    assert (row["name"], row["work"], row["run"]["status"]) == ("daily review", "wright", "failed")
    assert "no connection" in row["run"]["error"] and row["run"]["openable"]


def test_a_run_that_ended_well_still_says_what_it_was_refused(runs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work_recent, "open_autonomy_store", lambda _root, _source: _Shared(runs.store))
    run_id = runs(_Replies(
        response(calls=[{"id": "c1", "name": "write", "arguments": {"file": "a.txt", "content": "x"}}]),
        response(content="could not", calls=[]),
    ), [tool for tool in tools if tool.name == "write"])
    assert _only(runs.workspace) == ("wright", "completed", True, 1)
    directory = SessionDirectory(runs.workspace, base_args=argparse.Namespace())
    try:
        directory.relabel(run_id, "Kept")
    finally:
        directory.shutdown()
    # Now it is a conversation, where one reads it, and nothing new.
    assert _only(runs.workspace) == ("wright", "completed", True, 0)


def test_the_runs_of_a_schedule_stand_beside_each_other(runs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work_recent, "open_autonomy_store", lambda _root, _source: _Shared(runs.store))
    run_id = runs(_Replies(RuntimeError("no connection")))
    found = work_recent.runs_beside(runs.workspace, run_id)
    assert (found["name"], found["work"]) == ("daily review", "wright")
    assert [(run["id"], run["status"], run["openable"]) for run in found["runs"]] == [(run_id, "failed", True)]
    with pytest.raises(ScheduleApiError):
        work_recent.runs_beside(runs.workspace, "run_none")


def test_a_run_that_cannot_go_on_without_an_answer_says_so(runs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work_recent, "open_autonomy_store", lambda _root, _source: _Shared(runs.store))
    model = _Replies(response(content="Two letters are ready.\n\n❓ Whose address is it?", calls=[]))
    run_id = runs(model)
    [row] = work_recent.recent_of_works(runs.workspace)["schedules"]
    assert row["run"]["status"] == "completed" and row["run"]["question"] == "Whose address is it?"
    assert (row["news"]["kind"], row["news"]["question"]) == ("asks", "Whose address is it?")
    assert work_recent.runs_beside(runs.workspace, run_id)["runs"][0]["question"] == "Whose address is it?"
    # As a conversation it is answered there.
    directory = SessionDirectory(runs.workspace, base_args=argparse.Namespace())
    try:
        directory.relabel(run_id, "Kept")
    finally:
        directory.shutdown()
    assert work_recent.recent_of_works(runs.workspace)["schedules"][0]["run"]["question"] == ""


@pytest.mark.parametrize("answer, question", [
    ("Done.\n**❓ Where to?**\n", "Where to?"), ("Not done. ❓ Where to?", "Where to?"), ("❓ Where to?\nSaved in letters/.", ""), ("Anything else?", ""), ("", ""),
])
def test_only_the_marked_last_line_is_a_question(answer, question):
    assert question_in(answer) == question


def _went(*ends):
    """The newest first: "bad", "no" for refused, "ok", "now" for one that goes on, "x" for cancelled; * was looked at."""
    status = {"bad": "failed", "no": "completed", "ok": "completed", "now": "running", "x": "cancelled"}
    names = [name.rstrip("*") for name in ends]
    item = LatestRuns(
        {"id": "job"},
        [{"id": f"r{at}", "status": status[name], "error": "", "ended_at": None if name == "now" else 1.0}
         for at, name in enumerate(names)],
        {f"r{at}": int(name == "no") for at, name in enumerate(names) if ends[at].endswith("*")},
    )
    refused = {f"r{at}" for at, name in enumerate(names) if name == "no"}
    return item, refused


@pytest.mark.parametrize("went, news", [
    (["bad"], ("failed", "r0", 1)),
    (["bad", "bad", "ok"], ("failed", "r0", 2)),
    (["no", "bad"], ("refused", "r0", 2)),
    (["ok", "bad"], ("done", "r0", 0)),
    (["now", "bad"], ("failed", "r1", 1)),
    (["x", "bad"], ("failed", "r1", 1)),
    (["now"], None),
    (["bad*"], None),
    (["ok*", "bad"], None),
    # Having looked once is enough, until it goes well and wrong again.
    (["bad", "no", "bad*", "ok"], None),
    (["bad", "ok", "bad*"], ("failed", "r0", 1)),
    (["bad", "ok*", "bad"], ("failed", "r0", 1)),
])
def test_what_nobody_has_seen_of_a_schedule(monkeypatch, tmp_path, went, news):
    item, refused = _went(*went)
    monkeypatch.setattr(work_recent, "_kept", lambda _root, run, _seen: {
        "openable": True, "opened": False, "refused": int(run["id"] in refused),
    })
    found = work_recent._news(tmp_path, item)
    assert (found and (found["kind"], found["run_id"], found["count"])) == news


def test_a_run_is_no_news_once_someone_looked(runs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work_recent, "open_autonomy_store", lambda _root, _source: _Shared(runs.store))
    run_id = runs(_Replies(RuntimeError("no connection")))
    [row] = work_recent.recent_of_works(runs.workspace)["schedules"]
    assert row["news"]["kind"] == "failed" and "no connection" in row["news"]["error"]
    work_recent.see_run(runs.workspace, run_id)
    [row] = work_recent.recent_of_works(runs.workspace)["schedules"]
    assert row["news"] is None and row["run"]["status"] == "failed"
    with pytest.raises(ScheduleApiError):
        work_recent.see_run(runs.workspace, "run_missing")


def test_what_ended_before_an_update_is_no_news(tmp_path):
    path = tmp_path / "tasks.sqlite3"
    trigger = TriggerSpec(type="once", run_at=0)
    with closing(AutonomyStore(path, session_id="project", workspace_dir=tmp_path)) as store:
        job = store.create_job(name="old", prompt="p", trigger=trigger, now=0)
        [ended] = store.materialize_due(now=0)
        store.claim_next_run(now=0)
        store.start_run(ended)
        store.finish_run(ended, status="failed", error="no")
        store._conn.execute("DROP TABLE seen_runs")
        store._conn.commit()
    with closing(AutonomyStore(path, session_id="project", workspace_dir=tmp_path)) as store:
        assert store.seen_runs(job.id) == {ended: 0}
    with closing(AutonomyStore(path, session_id="project", workspace_dir=tmp_path)) as store:
        later = store.create_job(name="new", prompt="p", trigger=trigger, now=0)
        [run_id] = store.materialize_due(now=0)
        store.mark_run_seen(run_id, 2)
        store.mark_run_seen(run_id, 0)  # looking again changes nothing
        assert store.seen_runs(later.id) == {run_id: 2}


@pytest.mark.parametrize("data, refused", [
    ({"network_denials": [{"host": "example.com"}]}, True),
    # No permission would have helped.
    ({"network_denials": [{"host": "example.com", "reason": "could not resolve"}]}, False),
    ({"sandbox_denial": {"path": ""}}, True),
    ({"permission": {"decision": "deny"}}, True),
    ({"permission": {"decision": "allow"}}, False),
    ({"returncode": 1}, False),
    (None, False),
])
def test_what_the_sandbox_stopped_was_refused_too(data, refused):
    assert was_refused(ToolResult.fail("no", data=data)) is refused


def test_the_requests_of_a_run_and_its_helpers_count_for_its_work():
    class Client:
        current_work = staticmethod(lambda: "host")
        fast_client = None

    host = Client()
    host.fast_client = Client()
    copied = client_for_work(host, "review")
    assert (copied.current_work(), copied.fast_client.current_work()) == ("review", "review")
    assert (host.current_work(), host.fast_client.current_work()) == ("host", "host")


class _Shared:
    """The store of the test, which goes on after it was read."""

    def __init__(self, store):
        self._store = store

    def __getattr__(self, name):
        return getattr(self._store, name)

    def close(self):
        pass
