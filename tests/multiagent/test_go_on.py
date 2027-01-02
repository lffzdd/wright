"""A subagent that is told more: while it runs, after it ended, and after a restart."""

import json
import queue
import threading

import pytest

from tests.multiagent.test_integration import ScriptLLM, _final, _tool
from tests.runtime_helpers import tool_runtime_for_session
from wright.application.agent import AgentBackgroundRuntime, build_agent_tools
from wright.application.execution.agent_operations import agent_completion_notice
from wright.application.execution.services import RuntimeServices
from wright.application.session.directory import SessionDirectory
from wright.application.session.notices import end_already_read
from wright.domain.model.agent.control import (
    AgentControlConfig,
    AgentControlError,
    AgentControlPlane,
)
from wright.domain.model.session import Session
from wright.infrastructure.tools.file import read_file_tool


class RecordingLLM(ScriptLLM):
    """Keeps what each request held."""

    def __init__(self, turns):
        super().__init__(turns)
        self.requests = []

    def __call__(self, messages, **kwargs):
        self.requests.append([
            (message.get("role"), message.get("content")) if isinstance(message, dict) else (message.role, message.text) for message in messages
        ])
        yield from super().__call__(messages, **kwargs)


class Desk:
    """A root session with the agent tools, and what a model would do with them."""

    def __init__(self, tmp_path, llm, session=None, background=True):
        self.session = session or Session.create("root", tmp_path)
        self.events = queue.Queue()
        self.tmp_path = tmp_path
        self.background = AgentBackgroundRuntime(self.events, max_workers=2) if background else None
        self.tools = {tool.name: tool for tool in build_agent_tools(llm, [read_file_tool], render_subagents=False)}

    def call(self, name, call_id="call_1", **arguments):
        runtime = tool_runtime_for_session(
            self.session, tool_name=name, tool_call_id=call_id, workspace_dir=self.tmp_path,
            cwd_provider=self.session.get_cwd, services=RuntimeServices(agent_background=self.background),
        )
        return self.tools[name].call(arguments, runtime)

    def ended(self):
        kind, task_id = self.events.get(timeout=10)
        assert kind == "TASK_DONE"
        return self.session.control_plane.get(task_id)

    def close(self):
        if self.background is not None:
            self.background.shutdown(self.session.control_plane)


def words(request):
    return [str(content) for _, content in request]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = tmp_path / "work"
    root.mkdir()
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    return root


def test_one_that_ended_goes_on_with_what_it_knew(workspace):
    llm = RecordingLLM([_tool("read", file="calc.py"), _final("it adds"), _final("it has no tests")])
    desk = Desk(workspace, llm)
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="explain add").data["agent_task_id"]
    desk.session.mark_completed()
    desk.session.append_message({"role": "user", "content": "and now?"})
    desk.session.begin_user_turn("second")

    told = desk.call("spawn_agent", "call_2", agent_task_id=task_id, task="does it have tests?", run_in_background=True)

    assert told.ok and told.data["agent_task_id"] == task_id and told.data["status"] == "running"
    record = desk.ended()
    assert (record.id, record.status, record.result, record.rounds) == (task_id, "completed", "it has no tests", 2)
    # Its whole earlier conversation is in front of it, with the new message at the end.
    last = words(llm.requests[-1])
    assert any("explain add" in text for text in last) and any("return a + b" in text for text in last)
    assert any("it adds" in text for text in last) and any("does it have tests?" in text for text in last)
    assert record.root_turn_id == desk.session.agent_root_turn_id and record.steps_used == 3
    desk.close()


def test_the_result_comes_with_what_it_answers(workspace):
    desk = Desk(workspace, RecordingLLM([_final("3"), _final("4")]))
    desk.session.begin_user_turn("first")
    first = desk.call("spawn_agent", task="count the .md files").data
    assert "answers" not in first
    task_id = first["agent_task_id"]

    desk.call("spawn_agent", "call_2", agent_task_id=task_id, task="now the .py files", run_in_background=True)
    desk.ended()

    # Next to the first task alone, "4" read as the count of the .md files.
    waited = desk.call("wait_agent", "call_3", agent_task_id=task_id).data
    assert (waited["answers"], waited["result"]) == ("now the .py files", "4")
    notice = agent_completion_notice(desk.session.control_plane, task_id)["task"]
    assert (notice["answers"], notice["result"]) == ("now the .py files", "4")
    kept = AgentControlPlane.from_snapshot(desk.session.control_plane.snapshot()).get(task_id)
    assert kept.last_message == "now the .py files"
    desk.close()


def test_a_running_one_reads_it_after_its_step(workspace):
    reached, go = threading.Event(), threading.Event()

    class Slow(RecordingLLM):
        def __call__(self, messages, **kwargs):
            if not self.requests:
                reached.set()
                assert go.wait(10)
            yield from super().__call__(messages, **kwargs)

    llm = Slow([_tool("read", file="calc.py"), _final("done")])
    desk = Desk(workspace, llm)
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="explain add", run_in_background=True).data["agent_task_id"]
    assert reached.wait(10)

    told = desk.call("spawn_agent", agent_task_id=task_id, task="look at sub too", run_in_background=True)
    go.set()

    assert told.data["status"] == "running" and "after its current step" in told.data["message"]
    record = desk.ended()
    assert record.rounds == 1 and record.status == "completed"
    assert not any("look at sub too" in text for text in words(llm.requests[0]))
    assert any("look at sub too" in text for text in words(llm.requests[1]))
    desk.close()


def test_a_message_that_comes_while_it_answers_is_not_lost(workspace):
    desk = None

    class Late(RecordingLLM):
        def __call__(self, messages, **kwargs):
            if not self.requests:
                [task] = desk.session.control_plane.tree()
                assert desk.session.control_plane.send_message(task["id"], "one more thing")
            yield from super().__call__(messages, **kwargs)

    llm = Late([_final("first answer"), _final("second answer")])
    desk = Desk(workspace, llm)
    desk.session.begin_user_turn("first")
    result = desk.call("spawn_agent", task="explain add")

    assert result.data["result"] == "second answer"
    assert any("one more thing" in text for text in words(llm.requests[1]))
    desk.close()


def test_it_goes_on_after_wright_was_started_again(workspace):
    desk = Desk(workspace, RecordingLLM([_tool("read", file="calc.py"), _final("it adds")]))
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="explain add").data["agent_task_id"]
    directory = SessionDirectory(workspace)
    directory.checkpoints.save(desk.session)
    desk.close()

    llm = RecordingLLM([_final("still know it")])
    again = Desk(workspace, llm, directory.checkpoints.load(desk.session.session_id))
    again.call("spawn_agent", "call_2", agent_task_id=task_id, task="what was it?", run_in_background=True)

    assert again.ended().result == "still know it"
    assert any("return a + b" in text for text in words(llm.requests[0]))
    again.close()


def test_one_that_was_stopped_can_be_told_to_go_on(workspace):
    desk = Desk(workspace, RecordingLLM([_final("a"), _final("b")]))
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="t").data["agent_task_id"]
    plane = desk.session.control_plane
    plane.reopen_task(task_id, root_turn_id="", requested_steps=5)
    plane.request_cancel(task_id, "stop")
    plane.finish_task(task_id, status="cancelled", steps_used=1)

    desk.call("spawn_agent", agent_task_id=task_id, task="go on", run_in_background=True)

    record = desk.ended()
    assert (record.status, record.result, record.cancel_requested, record.error) == ("completed", "b", False, "")
    desk.close()


def test_without_a_background_it_answers_at_once(workspace):
    desk = Desk(workspace, RecordingLLM([_final("a"), _final("b")]), background=False)
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="t").data["agent_task_id"]
    told = desk.call("spawn_agent", agent_task_id=task_id, task="more", run_in_background=True)
    assert told.data["terminal"] and told.data["result"] == "b" and told.data["round"] == 2


def test_one_whose_conversation_is_gone_says_so(workspace):
    desk = Desk(workspace, RecordingLLM([_final("a")]))
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="t").data["agent_task_id"]
    desk.session.control_plane._transcripts.clear()
    told = desk.call("spawn_agent", agent_task_id=task_id, task="more", run_in_background=True)
    assert not told.ok and "no longer kept" in told.err
    assert desk.session.control_plane.get(task_id).status == "completed"
    assert not desk.call("spawn_agent", agent_task_id="nobody", task="hi", run_in_background=True).ok
    desk.close()


def test_the_second_end_is_told_too(workspace):
    desk = Desk(workspace, RecordingLLM([_final("a"), _final("b")]))
    session = desk.session
    session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="t").data["agent_task_id"]
    body = json.dumps({"ok": True, "data": {"agent_task_id": task_id, "terminal": True}})
    session.append_message({"role": "tool", "tool_call_id": "call_1", "content": body})
    assert end_already_read(session, task_id)

    desk.call("spawn_agent", agent_task_id=task_id, task="more", run_in_background=True)
    desk.ended()

    assert not end_already_read(session, task_id)
    desk.close()


def test_the_agent_hears_what_the_user_told_its_subagent():
    plane = AgentControlPlane()
    record = plane.begin_task(root_turn_id="t", parent_id=None, tool_call_id="c", depth=1, task="t", requested_steps=5)
    assert plane.send_message(record.id, "use tabs", by_user=True)
    plane.finish_task(record.id, status="completed", steps_used=1, result="ok")

    task = agent_completion_notice(plane, record.id)["task"]

    assert task["told_by_user"] == ["use tabs"] and "directly" in task["note"]
    # The next round starts without them.
    assert plane.reopen_task(record.id, root_turn_id="u", requested_steps=1).user_messages == []


def test_a_new_turn_pays_only_for_what_is_new():
    plane = AgentControlPlane(AgentControlConfig(max_steps_per_turn=10, max_tokens_per_turn=1_000))
    record = plane.begin_task(root_turn_id="t1", parent_id=None, tool_call_id="c", depth=1, task="t", requested_steps=10)
    plane.add_usage(record.id, 900, 0, 900, steps_used=9)
    plane.finish_task(record.id, status="completed", steps_used=9)

    again = plane.reopen_task(record.id, root_turn_id="t2", requested_steps=50)
    assert again.step_budget == 19  # nine used before, ten of this turn
    plane.add_usage(record.id, 500, 0, 500, steps_used=12)
    assert not plane.is_cancelled(record.id)
    plane.add_usage(record.id, 600, 0, 600, steps_used=13)
    assert plane.is_cancelled(record.id)
    # What is saved can be read again.
    AgentControlPlane.from_snapshot(plane.snapshot())


def test_only_one_of_two_can_wake_it():
    plane = AgentControlPlane()
    record = plane.begin_task(root_turn_id="t", parent_id=None, tool_call_id="c", depth=1, task="t", requested_steps=5)
    with pytest.raises(AgentControlError, match="still running"):
        plane.reopen_task(record.id, root_turn_id="t", requested_steps=5)
    # It hears no more once it has looked for the last time.
    assert plane.take_messages(record.id, last=True) == []
    assert plane.send_message(record.id, "late") is False


def test_a_request_never_carries_another_providers_state(workspace):
    from wright.application.agent.subagent import without_provider_state
    from wright.domain.model.session import DelegatedTranscript, MessageRecord

    kept = DelegatedTranscript(message_records=[MessageRecord("msg_1", {"role": "assistant", "content": "x", "provider_state": {"a": 1}}, "model_output")])
    assert without_provider_state(kept).message_records[0].message == {"role": "assistant", "content": "x"}
    assert "provider_state" in kept.message_records[0].message


