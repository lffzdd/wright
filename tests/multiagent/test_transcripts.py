"""A subagent's transcript: readable while it runs, kept when it ends, saved with the session."""

import threading

import pytest

from tests.multiagent.test_integration import ScriptLLM, _final, _tool
from tests.responses import event, response
from tests.runtime_helpers import tool_runtime_for_session
from tests.test_session_service import _runtime
from wright.application.agent import make_spawn_agent_tool
from wright.application.session.directory import SessionDirectory
from wright.application.session.service import SessionService
from wright.application.session_runtime.errors import SessionServiceError
from wright.application.workspace.timeline import project_subagent_timeline
from wright.domain.model.agent.control import TRANSCRIPTS_KEPT, AgentControlPlane
from wright.domain.model.session import DelegatedTranscript, Session
from wright.infrastructure.tools.file import read_file_tool


class MemoryRequestLog:
    def __init__(self):
        self.requests: dict[str, dict] = {}
        self._lock = threading.Lock()

    def record(self, request):
        with self._lock:
            request_id = f"req-{len(self.requests) + 1}"
            self.requests[request_id] = {**request, "id": request_id}
            return request_id

    def finish(self, request_id, response):
        self.requests[request_id]["response"] = response

    def read(self, request_id):
        return self.requests.get(request_id)


def _spawn(session, tmp_path, llm, **options):
    spawn = make_spawn_agent_tool(llm, [read_file_tool], max_depth=1, render_subagents=False, **options)
    runtime = tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call_1", workspace_dir=tmp_path, cwd_provider=session.get_cwd,
    )
    return spawn.call({"task": "explain add"}, runtime)


def _root(tmp_path):
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    return session


def test_finished_child_keeps_its_tool_calls_and_requests(tmp_path):
    session = _root(tmp_path)
    log = MemoryRequestLog()
    result = _spawn(session, tmp_path, ScriptLLM([_tool("read", file="calc.py"), _final("add sums two numbers")]),
                    request_log=log)

    task_id = result.data["agent_task_id"]
    # A copy of the records, not the child's session, once it has ended.
    assert isinstance(session.control_plane.transcript(task_id), DelegatedTranscript)
    view = project_subagent_timeline(session, task_id)
    tools = [item for item in view["items"] if item["kind"] != "text"]
    assert [(item["name"], item["phase"]) for item in tools] == [("read", "succeeded")]
    assert view["items"][-1]["text"] == "add sums two numbers"
    # Each child request sits in the parent's log, and the transcript names them.
    assert len(view["requests"]) == 2 and set(view["requests"]) == set(log.requests)


def test_running_child_is_read_from_its_live_session(tmp_path):
    session = _root(tmp_path)
    seen: list[list[str]] = []

    class PeekLLM:
        context_limit = 128_000

        def __init__(self):
            self.calls = 0

        def __call__(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                yield event(response(content=None, calls=[{"name": "read", "arguments": {"file": "calc.py"}}]))
                return
            # Mid-run, as a page refreshed now would ask for it.
            [task] = session.control_plane.tree(None)
            assert isinstance(session.control_plane.transcript(task["id"]), Session)
            items = project_subagent_timeline(session, task["id"])["items"]
            seen.append([item.get("name", "") for item in items if item["kind"] != "text"])
            yield event(_final("done"))

    _spawn(session, tmp_path, PeekLLM())

    assert seen == [["read"]]


def test_transcripts_are_saved_with_the_session(tmp_path):
    session = _root(tmp_path)
    result = _spawn(session, tmp_path, ScriptLLM([_tool("read", file="calc.py"), _final("done")]))
    task_id = result.data["agent_task_id"]
    before = project_subagent_timeline(session, task_id)
    directory = SessionDirectory(tmp_path)
    directory.checkpoints.save(session)

    assert directory.subagent_timeline(session.session_id, task_id) == before


def test_a_child_cut_off_mid_call_does_not_show_that_call_running_after_restart(tmp_path):
    session = _root(tmp_path)
    result = _spawn(session, tmp_path, ScriptLLM([_tool("read", file="calc.py"), _final("done")]))
    task_id = result.data["agent_task_id"]
    kept = session.control_plane.transcript(task_id)
    next(iter(kept.tool_executions.values())).status = "running"
    directory = SessionDirectory(tmp_path)
    directory.checkpoints.save(session)

    restored = directory.checkpoints.load(session.session_id)

    [execution] = restored.control_plane.transcript(task_id).tool_executions.values()
    assert execution.status == "failed"


def test_only_the_newest_finished_transcripts_are_kept(tmp_path):
    plane = AgentControlPlane()
    ids = []
    for index in range(TRANSCRIPTS_KEPT + 2):
        record = plane.begin_task(
            root_turn_id=f"turn-{index}", parent_id=None, tool_call_id=f"c{index}", depth=1, task="t",
            requested_steps=1,
        )
        ids.append(record.id)
        if index > 0:
            plane.finish_task(record.id, status="completed", steps_used=1)
        plane.attach_transcript(record.id, DelegatedTranscript())

    kept = plane.transcripts()
    assert len(kept) == TRANSCRIPTS_KEPT
    # The oldest is still running, so it stays; the next two oldest finished ones go.
    assert ids[0] in kept and ids[1] not in kept and ids[2] not in kept


def test_the_person_can_stop_one_subagent(tmp_path):
    runtime = _runtime()
    plane = AgentControlPlane()
    runtime.session_state.control_plane = plane
    record = plane.begin_task(
        root_turn_id="turn", parent_id=None, tool_call_id="c1", depth=1, task="t", requested_steps=5,
    )
    service = SessionService(runtime, shutdown=lambda _: None)

    stopped = service.cancel_subagent(record.id)

    assert stopped == {"task_id": record.id, "status": "running", "cancel_requested": True}
    assert plane.cancellation_reason(record.id) == "Stopped by the user"
    with pytest.raises(SessionServiceError):
        service.cancel_subagent("missing")
    with pytest.raises(SessionServiceError):
        service.subagent_timeline(record.id)
    service.close(wait_timeout=1)


def test_saved_session_without_the_subagent_says_so(tmp_path):
    session = _root(tmp_path)
    directory = SessionDirectory(tmp_path)
    directory.checkpoints.save(session)
    with pytest.raises(Exception, match="no transcript"):
        directory.subagent_timeline(session.session_id, "a000000000")
