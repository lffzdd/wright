"""The exact tools each kind of agent is offered, read from its first model request."""

from __future__ import annotations

import queue
import sys

import pytest

from tests.permission_helpers import memory_permissions
from tests.responses import event, response
from tests.runtime_helpers import tool_runtime_for_session
from wright.application.agent import AgentBackgroundRuntime, make_spawn_agent_tool
from wright.application.composition import toolset as composition
from wright.application.composition.job_runner import launch_job_run
from wright.application.composition.runtime import (
    RuntimeConfig,
    assemble_runtime,
    shutdown_runtime,
)
from wright.application.execution.services import RuntimeServices
from wright.application.scheduling.scheduler import JobScheduler
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.model.session import Session
from wright.domain.model.tool_names import SEARCH_TOOLS
from wright.domain.policy import PermissionSettings
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.storage.skill_registry import SkillRegistry
from wright.infrastructure.tools import ask_user_tool, tools
from wright.infrastructure.tools.knowledge import build_knowledge_tools
from wright.infrastructure.tools.loop_tools import manage_loop_tool
from wright.infrastructure.tools.skill_tools import build_skill_tools

# Commands do the searching, but not on Windows.
BASE = {*(SEARCH_TOOLS if sys.platform == "win32" else ()), "read", "edit", "write", "shell", "update_plan", "web_fetch", "notebook_edit"}


class RecordingLLM:
    """Delegates once when it can, then answers; keeps the tools of every request."""

    context_limit = 128_000

    def __init__(self):
        self.requests: list[dict[str, dict]] = []

    def __call__(self, messages, **kwargs):
        offered = {(tool.get("function") or tool)["name"]: tool.get("function") or tool for tool in kwargs["tools"]}
        self.requests.append(offered)
        if "spawn_agent" in offered and len(self.requests) == 1:
            yield event(response(content=None, calls=[{"name": "spawn_agent", "arguments": {"task": "look"}}]))
        else:
            yield event(response(content="done", calls=[]))


@pytest.fixture
def every_tool(tmp_path):
    """The shared tools plus ones only the main agent may have."""
    return [
        *tools, *build_knowledge_tools(object()), ask_user_tool, manage_loop_tool,
        *build_skill_tools(SkillRegistry(tmp_path / "skills")),
    ]


def _shell_is_foreground_only(schema) -> bool:
    properties = schema["parameters"]["properties"]
    return properties["run_in_background"].get("const") is False and "ports" not in properties


def test_child_tools(tmp_path, every_tool):
    llm = RecordingLLM()
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(llm, every_tool, render_subagents=False)
    result = spawn.call({"task": "look"}, tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call", workspace_dir=tmp_path, cwd_provider=session.get_cwd,
    ))

    assert result.ok
    assert set(llm.requests[0]) == BASE | {"knowledge_search", "tool_search"}
    assert _shell_is_foreground_only(llm.requests[0]["shell"])


def test_durable_run_and_its_child_tools(tmp_path, every_tool):
    store = AutonomyStore(tmp_path / "tasks.sqlite3", session_id="session", workspace_dir=tmp_path)
    events = queue.Queue()
    background = AgentBackgroundRuntime(events, max_workers=1)
    scheduler = JobScheduler(store, events, poll_interval=1)
    store.create_job(name="job", prompt="look", trigger=TriggerSpec(type="once", run_at=0), now=0)
    run_id = store.materialize_due(now=0)[0]
    store.claim_next_run(now=0)
    session = Session.create("root", tmp_path)
    session.authorization.set_modes(permission_mode="bypass", interaction_mode="agent")
    llm = RecordingLLM()
    launch_job_run(
        run_id=run_id, execution=store, root_session=session, scheduler=scheduler, llm=llm, base_tools=every_tool,
        permission_service=memory_permissions(PermissionSettings(mode="bypass"), tmp_path),
        background_runtime=background,
        services=RuntimeServices(agent_background=background, durable_store=store, job_scheduler=scheduler),
    )
    events.get(timeout=10)
    background.shutdown(session.control_plane)
    store.close()

    durable, child = llm.requests[:2]
    assert set(durable) == BASE | {"knowledge_search", "spawn_agent", "tool_search"}
    # A durable run's child gets no more than the run itself.
    assert set(child) == BASE | {"knowledge_search", "tool_search"}
    assert _shell_is_foreground_only(durable["shell"]) and _shell_is_foreground_only(child["shell"])


def test_root_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(composition, "why_unavailable", lambda: "")
    for name in ("TAVILY_API_KEY", "BRAVE_API_KEY", "WRIGHT_SEARCH_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    runtime = assemble_runtime(RuntimeConfig(workspace=tmp_path, model="gpt-4o", with_rag=True), start_automation=False)
    try:
        names = set(runtime.agent.executor.tool_registry)
        assert not _shell_is_foreground_only(
            {"parameters": runtime.agent.executor.tool_registry["shell"].parameters})
    finally:
        shutdown_runtime(runtime)
    # Memory owns its own tools and tests them.
    assert {name for name in names if not name.startswith(("memory_", "commitment_"))} == BASE | {
        "knowledge_search", "ask_user", "manage_loop", "report_findings", "generate_image", "git_push", "create_pull_request", "load_skill", "tool_search", "call_tool",
        "spawn_agent", "wait_agent", "get_agent", "cancel_agent", "get_agent_tree", "message_agent", "merge_agent",
        "shell_output", "shell_kill", "list_commands",
        *(() if sys.platform == "win32" else {
            "browser_open", "browser_act", "browser_read", "browser_screenshot", "browser_eval"}),
        "create_schedule", "get_schedule", "list_schedules", "pause_schedule", "resume_schedule", "cancel_schedule",
        "list_schedule_runs", "get_schedule_run", "wait_schedule_run", "cancel_schedule_run",
    }
