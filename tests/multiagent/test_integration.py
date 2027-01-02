import time

import pytest

from tests.responses import event, response
from tests.runtime_helpers import tool_runtime_for_session
from wright.application.agent import (
    build_agent_tools,
    make_spawn_agent_tool,
)
from wright.application.composition.agent_factory import create_agent
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.agent.control import AgentControlConfig, AgentControlPlane
from wright.domain.model.llm.events import UsageEvent
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy import (
    PermissionPolicy,
    PermissionSettings,
)
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.infrastructure.tools.command import execute_command

pytestmark = pytest.mark.usefixtures("asks_first")


def _tool(name, **arguments):
    return response(content=None, calls=[{"name": name, "arguments": arguments}])


def _final(answer):
    return response(content=answer, calls=[])


class ScriptLLM:
    context_limit = 128_000

    def __init__(self, script):
        self.script = list(script)

    def __call__(self, messages, **kwargs):
        yield event(self.script.pop(0))


def test_nested_agents_form_one_shared_task_tree(tmp_path):
    llm = ScriptLLM([
        _tool("spawn_agent", agent_task_id="new", task="outer"),
        _tool("spawn_agent", agent_task_id="new", task="inner"),
        _final("inner done"),
        _final("outer done"),
        _final("root done"),
    ])
    session = Session.create("root", tmp_path)
    session.authorization.set_modes(permission_mode="bypass", interaction_mode="agent")
    permission_workflow = AuthorizationWorkflow(
        PermissionPolicy(PermissionSettings(mode="bypass"))
    )
    tools = build_agent_tools(
        llm, [], max_depth=2, render_subagents=False,
        permission_workflow=permission_workflow,
    )

    result = create_agent(
        llm, tools, session,
        permission_workflow=permission_workflow,
    ).run("root task")

    assert result == "root done"
    tree = session.control_plane.tree(session.agent_root_turn_id)
    assert len(tree) == 1
    assert tree[0]["task"] == "outer"
    assert tree[0]["status"] == "completed"
    assert tree[0]["children"][0]["task"] == "inner"
    assert tree[0]["children"][0]["status"] == "completed"


class _Usage:
    prompt_tokens = 8
    completion_tokens = 5
    total_tokens = 13


class UsageLLM:
    context_limit = 128_000

    def __call__(self, messages, **kwargs):
        yield UsageEvent(_Usage())
        yield event(_final("would finish"))


def test_shared_token_budget_stops_child_before_accepting_final(tmp_path):
    session = Session.create("root", tmp_path)
    session.control_plane = AgentControlPlane(
        AgentControlConfig(max_tokens_per_turn=10)
    )
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(
        UsageLLM(), [], max_depth=1, render_subagents=False
    )
    runtime = tool_runtime_for_session(
        session,
        tool_name="spawn_agent",
        tool_call_id="call_1",
        workspace_dir=tmp_path,
        cwd_provider=session.get_cwd,
    )

    result = spawn.call({"task": "expensive"}, runtime)

    assert not result.ok
    assert result.data["status"] == "cancelled"
    task = session.control_plane.get(result.data["agent_task_id"])
    assert task.total_tokens == 13
    assert "token" in task.cancel_reason


class ReadThenSpendLLM:
    """Reads one file, then a step spends past the shared budget."""
    context_limit = 128_000

    def __init__(self):
        self.calls = 0

    def __call__(self, messages, **kwargs):
        self.calls += 1
        if self.calls == 1:
            yield event(response(content="Checking calc.py first.", calls=[{"name": "read", "arguments": {"file": "calc.py"}}]))
            return
        yield UsageEvent(_Usage())
        yield event(_final("would finish"))


def test_cut_off_child_reports_what_it_already_did(tmp_path):
    from wright.infrastructure.tools.file import read_file_tool

    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    session = Session.create("root", tmp_path)
    session.control_plane = AgentControlPlane(AgentControlConfig(max_tokens_per_turn=10))
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(ReadThenSpendLLM(), [read_file_tool], max_depth=1, render_subagents=False)
    runtime = tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call_1", workspace_dir=tmp_path, cwd_provider=session.get_cwd,
    )

    result = spawn.call({"task": "explain add"}, runtime)

    assert result.data["status"] == "cancelled"
    progress = result.data["result"]
    assert "read" in progress and "calc.py" in progress
    assert "Checking calc.py first." in progress


class SlowFinalLLM:
    context_limit = 128_000

    def __call__(self, messages, **kwargs):
        time.sleep(0.05)
        yield event(_final("too late"))


def test_executor_deadline_propagates_to_child_control_state(tmp_path):
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(
        SlowFinalLLM(), [], max_depth=1, child_timeout=0.01,
        render_subagents=False
    )
    session.authorization.set_modes(permission_mode="bypass", interaction_mode="agent")
    executor = ToolDispatchService(
        {"spawn_agent": spawn},
        assemble_tool_capabilities(session, None, None),
        tool_timeout=0.01,
        session=session,
        permission_policy=PermissionPolicy(PermissionSettings(mode="bypass")),
    )

    outcome = executor.execute([
        ToolCall("spawn_agent", {"agent_task_id": "new", "task": "slow"}, "call_1")
    ])[0]

    assert outcome.status == "timeout"
    assert outcome.result.data["agent_task_id"]
    tree = session.control_plane.tree(session.agent_root_turn_id)
    assert tree[0]["status"] == "timed_out"


def test_control_plane_changes_are_checkpointed_and_live_tasks_recover_unknown(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session = Session.create("root", workspace)
    session.begin_user_turn("root")
    store = FileSessionRepository(tmp_path / "checkpoints")
    create_agent(
        ScriptLLM([_final("unused")]),
        [],
        session,
        checkpoint_store=store,
    )

    running = session.control_plane.begin_task(
        root_turn_id=session.agent_root_turn_id,
        parent_id=None,
        tool_call_id="call_1",
        depth=1,
        task="in flight",
        requested_steps=5,
    )
    restored = store.load(session.session_id)

    recovered = restored.control_plane.get(running.id)
    assert recovered.status == "failed"
    assert "unknown" in recovered.error


def test_spawn_emits_structured_lifecycle_events(tmp_path):
    events = []
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(
        ScriptLLM([_final("done")]),
        [],
        max_depth=1,
        render_subagents=False,
    )
    runtime = tool_runtime_for_session(
        session,
        tool_name="spawn_agent",
        tool_call_id="call_1",
        workspace_dir=tmp_path,
        cwd_provider=session.get_cwd,
        emit_progress=events.append,
    )

    result = spawn.call({"task": "observable"}, runtime)

    assert result.ok
    assert [event["status"] for event in events] == ["running", "completed"]
    assert events[0]["task_id"] == result.data["agent_task_id"]
    # The UI places the child under the spawn_agent call that started it.
    assert {event["tool_call_id"] for event in events} == {"call_1"}
    assert events[-1]["step_budget"] > 0 and events[-1]["error"] == ""
    # The card shows the child's answer without waiting for a snapshot.
    assert events[0]["result"] == "" and events[-1]["result"] == "done"


def test_a_running_child_reports_each_step(tmp_path):
    class MeteredLLM(ScriptLLM):
        def __call__(self, messages, **kwargs):
            yield UsageEvent(_Usage())
            yield from super().__call__(messages, **kwargs)

    events = []
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    script = [_tool("missing_tool"), _final("done")]
    spawn = make_spawn_agent_tool(MeteredLLM(script), [], max_depth=1, render_subagents=False)
    runtime = tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call_1", workspace_dir=tmp_path,
        cwd_provider=session.get_cwd, emit_progress=events.append,
    )

    assert spawn.call({"task": "observable"}, runtime).ok

    running = [event for event in events if event["status"] == "running"]
    assert [event["steps"] for event in running] == [0, 1, 2]
    assert running[0]["usage"] == 0 < running[1]["usage"] < running[2]["usage"]
    assert all(event["started_at"] and event["ended_at"] is None for event in running)
    assert events[-1]["status"] == "completed" and events[-1]["steps"] == 2
    assert events[-1]["ended_at"] >= events[-1]["started_at"]


def test_a_spawn_title_names_the_child_for_people(tmp_path):
    events = []
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(ScriptLLM([_final("done")]), [], max_depth=1, render_subagents=False)
    runtime = tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call_1", workspace_dir=tmp_path,
        cwd_provider=session.get_cwd, emit_progress=events.append,
    )

    result = spawn.call({"task": "Read every route file and list them", "title": "  Map the\nroutes  "}, runtime)

    record = session.control_plane.get(result.data["agent_task_id"])
    assert record.title == "Map the routes"
    assert {event["title"] for event in events} == {"Map the routes"}
    restored = AgentControlPlane.from_snapshot(session.control_plane.snapshot())
    assert restored.get(record.id).title == "Map the routes"


def test_child_runtime_cannot_leave_background_processes(tmp_path):
    session = Session.create("child", tmp_path)
    runtime = tool_runtime_for_session(
        session,
        tool_name="shell",
        workspace_dir=tmp_path,
        cwd_provider=session.get_cwd,
        allow_background_tasks=False,
    )

    immediate = execute_command(
        "sleep 1", run_in_background=True, runtime=runtime
    )
    timed = execute_command("sleep 0.1", timeout=0, runtime=runtime)

    assert not immediate.ok
    assert not timed.ok
    assert session.commands == {}


def test_child_approval_names_the_child_and_stays_off_the_root_turn(tmp_path):
    from wright.application.session_runtime.events import SessionEvents
    from wright.application.session_runtime.interaction import RoutedPrompter
    from wright.application.session_runtime.publisher import EventPublisher
    from wright.application.tool_execution.approval import InteractiveApprovalHandler
    from wright.infrastructure.tools.file import write_file_tool

    class Hub:
        def __init__(self):
            self.payloads = []

        def request(self, kind, payload, **_kwargs):
            self.payloads.append(payload)
            return "allow_once"

    llm = ScriptLLM([
        _tool("spawn_agent", agent_task_id="new", task="write it"),
        _tool("write", file="note.txt", content="hi"),
        _final("child done"),
        _final("root done"),
    ])
    publisher = EventPublisher(project_id="project", session_id="root")
    events = SessionEvents(publisher)
    hub = Hub()
    permission_workflow = AuthorizationWorkflow(
        PermissionPolicy(PermissionSettings(mode="default")),
        approval_handler=InteractiveApprovalHandler(RoutedPrompter(hub), notify_phase=events.on_tool_phase),
    )
    session = Session.create("root", tmp_path)
    tools = build_agent_tools(
        llm, [write_file_tool], max_depth=1, permission_workflow=permission_workflow, publisher=publisher,
    )

    result = create_agent(llm, tools, session, permission_workflow=permission_workflow, events=events).run("go")

    assert result == "root done"
    assert (tmp_path / "note.txt").read_text() == "hi"
    child_id = session.control_plane.tree(session.agent_root_turn_id)[0]["id"]
    asked = [(p["tool_name"], p.get("agent_task_id"), p.get("agent_depth")) for p in hub.payloads]
    # Starting a subagent asks nothing; what it does is asked in its name.
    assert asked == [("write", child_id, 1)]
    waiting = [e for e in publisher.retained_events() if e.type == "tool.awaiting_approval"]
    assert [(e.payload["name"], e.payload.get("agent_task_id")) for e in waiting] == [("write", child_id)]
    # No event shows the child's call as the root agent's own.
    child_calls = [e for e in publisher.retained_events() if e.type.startswith("tool.") and e.payload.get("name") == "write"]
    assert child_calls and all(e.payload.get("agent_task_id") == child_id for e in child_calls)


def test_stopping_a_child_withdraws_its_open_approval(tmp_path):
    import threading

    from wright.application.session_runtime.events import SessionEvents
    from wright.application.session_runtime.interaction import RoutedPrompter
    from wright.application.session_runtime.publisher import EventPublisher
    from wright.application.tool_execution.approval import InteractiveApprovalHandler
    from wright.infrastructure.tools.file import write_file_tool
    from wright.interfaces.interaction import InteractionBroker

    llm = ScriptLLM([
        _tool("spawn_agent", agent_task_id="new", task="write it"),
        _tool("write", file="note.txt", content="hi"),
        _final("child should not get here"),
        _final("root done"),
    ])
    publisher = EventPublisher(project_id="project", session_id="root")
    events = SessionEvents(publisher)
    broker = InteractionBroker(publisher)
    asked = threading.Event()

    _, inbox = publisher.subscribe()

    def answer_root_only():
        while not asked.is_set():
            event = inbox.get(timeout=5)
            if event.type != "interaction.requested":
                continue
            if event.payload.get("agent_task_id"):
                asked.set()  # The child's question is left open, as a person away would.
            else:
                broker.resolve(event.payload["request_id"], "allow_once")

    threading.Thread(target=answer_root_only, daemon=True).start()
    permission_workflow = AuthorizationWorkflow(
        PermissionPolicy(PermissionSettings(mode="default")),
        approval_handler=InteractiveApprovalHandler(RoutedPrompter(broker), notify_phase=events.on_tool_phase),
    )
    session = Session.create("root", tmp_path)
    tools = build_agent_tools(
        llm, [write_file_tool], max_depth=1, permission_workflow=permission_workflow, publisher=publisher,
    )
    agent = create_agent(llm, tools, session, permission_workflow=permission_workflow, events=events)
    outcome: list[str] = []
    runner = threading.Thread(target=lambda: outcome.append(agent.run("go")))
    runner.start()
    assert asked.wait(5)
    child_id = session.control_plane.tree(session.agent_root_turn_id)[0]["id"]

    session.control_plane.request_cancel(child_id, "Stopped by the user")
    runner.join(10)

    assert not runner.is_alive()
    assert not (tmp_path / "note.txt").exists()
    assert session.control_plane.get(child_id).status == "cancelled"
    assert broker.snapshot() == []
    withdrawn = [e for e in publisher.retained_events() if e.type == "interaction.resolved"]
    assert withdrawn[-1].payload["status"] == "cancelled"
    # The parent reads that the child was stopped, not that someone refused the call.
    record = session.control_plane.get(child_id)
    assert record.error == "Stopped by the user"
    assert "write cancelled before it was approved" in record.result
    assert "Permission denied" not in record.result
