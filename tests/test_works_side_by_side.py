"""Works that cannot change files do not wait for the directory, and nobody waits for them."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from tests.test_blocks import opened, project  # noqa: F401
from wright.application.composition.job_runner import run_leaves_files_alone
from wright.application.composition.session_tools import tools_of
from wright.application.composition.works import WorkSettings
from wright.application.session.dispatch import _run_turn
from wright.application.session.service import SessionService
from wright.domain.model.tool_names import BUILTIN_TOOL_NAMES, FILE_SAFE_TOOLS
from wright.infrastructure.tools.mcp_client import McpManager, McpServerConfig

LOCAL = McpServerConfig("local", command="some-server")
REMOTE = McpServerConfig("remote", transport="http", url="https://mcp.example.com/mcp")


def _as(runtime, *blocks, works=()):
    made = WorkSettings("en").save(None, {"name": "One", "blocks": list(blocks), "works": list(works)})
    SessionService(runtime).set_work(made["id"])
    return made["id"]


def _held_by_another(runtime):
    root = runtime.project_context.execution_root
    return runtime.directory_coordinator.acquire(
        root, kind="turn", holder_id="other", session_id="other", label="session other",
    )


def test_what_can_change_files_is_not_called_safe():
    assert FILE_SAFE_TOOLS <= BUILTIN_TOOL_NAMES
    assert not FILE_SAFE_TOOLS & {
        "edit", "write", "notebook_edit", "shell", "spawn_agent", "message_agent", "merge_agent", "git_push",
        "create_pull_request",
    }


@pytest.mark.parametrize(("blocks", "beside"), [
    ((), True),
    (("read", "files", "web", "knowledge", "memory", "ask", "browser", "schedule", "skills"), True),
    (("read", "edit"), False),
    (("shell",), False),
    (("agents",), False),
    (("git",), False),
])
def test_only_a_work_without_a_way_to_change_files_goes_beside(opened, blocks, beside):  # noqa: F811
    runtime = opened()
    assert not runtime.session_tools.go_beside()
    _as(runtime, *blocks)
    assert runtime.session_tools.go_beside() is beside


def test_servers_on_this_machine_wait_and_remote_ones_do_not(opened):  # noqa: F811
    runtime = opened()
    tools = runtime.session_tools
    _as(runtime, "mcp")
    assert tools.go_beside()
    tools.manager.configs = [REMOTE]
    assert tools.go_beside()
    for config in (LOCAL, McpServerConfig("near", transport="http", url="http://localhost:3000/mcp")):
        tools.manager.configs = [REMOTE, config]
        assert not tools.go_beside()
    # Not among its blocks, so its servers do not matter.
    _as(runtime, "read")
    assert tools.go_beside()


def test_a_turn_that_cannot_change_files_runs_while_another_has_the_directory(opened):  # noqa: F811
    runtime = opened()
    work = _as(runtime, "read")
    held = _held_by_another(runtime)
    seen = []

    def turn():
        # The work gets more blocks meanwhile, which this turn must not pick up: it never waited.
        WorkSettings("en").save(work, {"blocks": ["read", "edit", "shell"]})
        runtime.agent.refresh_tools()
        seen.append({schema["name"] for schema in runtime.agent.tool_schemas})
        seen.append([lease["session_id"] for lease in runtime.directory_coordinator.describe(
            runtime.project_context.execution_root)["holders"]])

    try:
        _run_turn(runtime, turn, {"prompt": "hi"})
        assert "read" in seen[0] and not seen[0] & {"edit", "shell"} and seen[1] == ["other"]
        # The next one has them, and waits.
        runtime.agent_idle.set()
        waiting = threading.Thread(target=_run_turn, args=(runtime, lambda: seen.append("ran"), {"prompt": "hi"}))
        waiting.start()
        waiting.join(0.4)
        assert waiting.is_alive() and "ran" not in seen
    finally:
        held.release()
    waiting.join(5)
    assert "ran" in seen and "edit" in {schema["name"] for schema in runtime.agent.tool_schemas}


def test_nobody_waits_for_a_turn_that_cannot_change_files(opened):  # noqa: F811
    runtime = opened()
    _as(runtime, "read")
    occupied = []
    root = runtime.project_context.execution_root
    _run_turn(runtime, lambda: occupied.append(runtime.directory_coordinator.occupied(root)), {"prompt": "hi"})
    assert occupied == [False]


def test_a_scheduled_run_waits_only_as_a_work_that_can_change_files(opened):  # noqa: F811
    runtime = opened()
    works, every = WorkSettings("en"), runtime.session_tools.every_base_tool

    def beside(blocks, configs=(), **values):
        made = works.save(None, {"name": "Run", "blocks": blocks, **values})
        execution = SimpleNamespace(get_run=lambda _: SimpleNamespace(run_config={"work": made["id"]}))
        return run_leaves_files_alone(execution, "run", every, McpManager(list(configs)))

    assert tools_of(every, ["read"]) and beside(["read", "web"])
    assert not beside(["read", "edit"]) and not beside(["agents"]) and not beside(["read"], works=["coding"])
    assert beside(["mcp"], [REMOTE]) and not beside(["mcp"], [LOCAL])
    # Wright itself, and a work that is gone.
    for work in ("", "gone"):
        execution = SimpleNamespace(get_run=lambda _, work=work: SimpleNamespace(run_config={"work": work}))
        assert not run_leaves_files_alone(execution, "run", every, McpManager([]))
