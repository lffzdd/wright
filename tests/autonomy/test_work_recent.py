"""What the front page of a work tells about its scheduled runs."""

import argparse

import pytest

from tests.autonomy.test_run_conversations import _Replies, runs  # noqa: F401
from tests.responses import response
from wright.application.composition import work_recent
from wright.application.models.selection import client_for_work
from wright.application.session.directory import SessionDirectory
from wright.domain.model.tool import ToolResult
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
        directory.open_run(run_id)
    finally:
        directory.shutdown()
    # Now it is a conversation, where one reads it.
    assert _only(runs.workspace) == ("wright", "completed", True, 0)


@pytest.mark.parametrize("data, refused", [
    ({"network_denials": [{"host": "example.com"}]}, True),
    ({"sandbox_denial": {"path": ""}}, True),
    ({"permission": {"decision": "deny"}}, True),
    ({"permission": {"decision": "allow"}}, False),
    ({"returncode": 1}, False),
    (None, False),
])
def test_what_the_sandbox_stopped_was_refused_too(data, refused):
    assert work_recent._was_refused(ToolResult.fail("no", data=data)) is refused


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
