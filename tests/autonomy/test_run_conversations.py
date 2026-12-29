"""A finished scheduled run can be opened and continued like any other session."""

import argparse

import pytest

from tests.autonomy.test_agent_integration import ScriptLLM, _claim_run, _runtime
from tests.permission_helpers import memory_permissions
from tests.responses import event, response
from wright.application.composition import job_runner
from wright.application.composition.job_runner import launch_job_run
from wright.application.composition.stores import run_conversations
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.domain.policy import PermissionSettings


class _Replies(ScriptLLM):
    context_limit = 128_000
    model = "local/m"

    def __init__(self, *replies):
        super().__init__([])
        self.replies = list(replies)

    def __call__(self, _messages, **_kwargs):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        yield event(reply)


@pytest.fixture
def runs(tmp_path):
    workspace, store, session, scheduler, events, background, services = _runtime(tmp_path)

    def run(llm, tools=()):
        launch = launch_job_run(
            run_id=_claim_run(store), execution=store, root_session=session, scheduler=scheduler, llm=llm,
            base_tools=list(tools), permission_service=memory_permissions(PermissionSettings(), workspace),
            background_runtime=background, services=services,
        )
        events.get(timeout=5)
        return launch.session.session_id

    run.workspace, run.session, run.store = workspace, session, store
    yield run
    background.shutdown(session.control_plane)
    store.close()


def test_a_finished_run_opens_as_a_session_of_its_own(runs):
    runs.session.authorization.set_modes(permission_mode="bypass", interaction_mode="agent")
    run_id = runs(_Replies(
        response(calls=[{"id": "c1", "name": "spawn_agent", "arguments": {"task": "look around"}}]),
        response(content="nothing there", calls=[]),
        response(content="all done", calls=[]),
    ))
    assert runs.store.get_run(run_id).status == "completed"
    directory = SessionDirectory(runs.workspace, base_args=argparse.Namespace())
    try:
        assert run_id not in {row["session_id"] for row in directory.list_sessions()}
        assert directory.can_open_run(run_id)
        assert directory.open_run(run_id) == run_id
        assert directory.open_run(run_id) == run_id  # a second click opens the same one
        row = next(row for row in directory.list_sessions() if row["session_id"] == run_id)
        assert (row["user_goal"], row["recoverable"]) == ("daily review", True)
        opened = directory.checkpoints.load(run_id)
    finally:
        directory.shutdown()

    assert opened.current_run_status() == "completed"
    assert not run_conversations(runs.workspace).exists(run_id)
    users = [m["content"] for m in opened.wire_messages() if m["role"] == "user"]
    assert users == ["review the repository"]
    assert opened.wire_messages()[-1]["content"] == "all done"
    assert [run.source for run in opened.runs.values()] == ["user_input"]
    # It acts for itself now: no grants of its source, and only the subagent it started.
    assert opened.agent_task_id is None
    assert opened.model_name == "local/m"
    assert opened.authorization.permission_mode is None
    [child] = opened.control_plane.tree()
    assert (child["task"], child["depth"], child["parent_id"]) == ("look around", 1, None)


def test_a_failed_run_can_be_opened_too(runs):
    run_id = runs(_Replies(RuntimeError("no connection")))
    assert runs.store.get_run(run_id).status == "failed"
    saved = run_conversations(runs.workspace).load(run_id)
    assert saved.current_run_status() == "failed"


def test_only_the_latest_runs_are_kept(runs, monkeypatch):
    monkeypatch.setattr(job_runner, "RUN_CONVERSATIONS_KEPT", 1)
    first, second = (runs(ScriptLLM(["done"])) for _ in range(2))
    kept = run_conversations(runs.workspace)
    assert (kept.exists(first), kept.exists(second)) == (False, True)
    directory = SessionDirectory(runs.workspace, base_args=argparse.Namespace())
    try:
        with pytest.raises(SessionDirectoryError, match="nothing is kept"):
            directory.open_run(first)
    finally:
        directory.shutdown()


def test_a_run_ends_as_it_did_when_its_conversation_cannot_be_saved(runs, monkeypatch):
    def refuse(_root):
        raise OSError("disk full")

    monkeypatch.setattr(job_runner, "run_conversations", refuse)
    run_id = runs(ScriptLLM(["done"]))
    assert runs.store.get_run(run_id).status == "completed"
