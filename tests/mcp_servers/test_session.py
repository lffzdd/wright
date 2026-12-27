"""What a session, the model and the interfaces see of its MCP servers."""

import json
import queue
import sys
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tests.mcp_servers.helpers import (
    SERVER,
    alive,
    call,
    local,
    pids,
    rows,
    running,
    until,
)
from tests.responses import event, response
from tests.test_web_server import FakeManager
from wright.application.composition.agent_factory import create_agent
from wright.application.composition.capabilities import local_permission_service
from wright.application.composition.host import ApplicationHost
from wright.application.composition.mcp_tools import SessionMcpTools
from wright.application.session.controls import ControlAction, apply_control
from wright.application.session.service import SessionService, SessionServiceError
from wright.application.session_runtime.publisher import EventPublisher
from wright.domain.model.session import Session, SessionAuthorization
from wright.domain.model.tool import ToolResult
from wright.domain.model.tool_definition import Tool
from wright.infrastructure.persistence.autonomy_store import AutonomyStore
from wright.infrastructure.tools.mcp_client import McpServerConfig
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import set_locale
from wright.interfaces.interaction import InteractionBroker
from wright.interfaces.web.auth import BootstrapAuth
from wright.interfaces.web.runtime_manager import RuntimeManagerError
from wright.interfaces.web.server import create_app


def _plain(name):
    return Tool(name=name, description=name, parameters={"type": "object", "properties": {}},
                call=lambda args, runtime: ToolResult.success())


class ScriptLLM:
    context_limit = 128_000

    def __init__(self, *script):
        self.script = list(script)
        self.tools: list[str] = []
        self.requests: list[str] = []

    def __call__(self, messages, *, tools):
        self.tools.append(json.dumps(list(tools), sort_keys=True))
        self.requests.append(json.dumps(list(messages)))
        step = self.script.pop(0)
        if callable(step):
            step = step()
        yield event(step)


def _agent(manager, llm, tmp_path, *, disabled=()):
    session = Session.create("mcp", tmp_path)
    base = [_plain("before"), *SessionMcpTools.deferred(manager.tools()), _plain("after")]
    tools = list(base)
    source = SessionMcpTools(manager, session, base=base, tools=tools, slot=1, disabled=disabled)
    return create_agent(llm, tools, session, tool_source=source), base


def test_a_late_server_joins_at_the_next_request_and_its_absence_is_explained(tmp_path):
    with running(local("late", "--delay", "1.5"), wait=0.1) as manager:
        def arrive():
            assert until(lambda: rows(manager)["late"]["status"] == "connected")
            return response(calls=[{"name": "before", "arguments": {}}])

        llm = ScriptLLM(arrive, response(calls=[{"name": "mcp__late__echo", "arguments": {"text": "hi"}}]), response(content="done"),
                        response(content="again"))
        agent, base = _agent(manager, llm, tmp_path, disabled=("mcp__late__pid",))
        assert agent.run("go") == "done"
        assert agent.run("more") == "again"

        assert r'\"late\" is still connecting' in llm.requests[0] and "mcp__late__" not in llm.tools[0]
        assert "mcp-servers-unavailable" not in llm.requests[1]
        assert "mcp__late__echo" in llm.tools[1] and "mcp__late__pid" not in llm.tools[1]
        # Same place as at the start, and byte-identical from then on, so the prompt cache holds.
        assert llm.tools[1].index('"before"') < llm.tools[1].index("mcp__late__echo") < llm.tools[1].index('"after"')
        assert llm.tools[1] == llm.tools[2] == llm.tools[3]
        # Subagents start from this list.
        assert base[0].name == "before" and "mcp__late__echo" in {tool.name for tool in base}


def test_tools_added_and_withdrawn_while_running(tmp_path):
    def step(manager, tool, met):
        def run():
            call(manager, f"s__{tool}")
            assert until(lambda: met(rows(manager)["s"]["tools"]))
            return response(calls=[{"name": "before", "arguments": {}}])
        return run

    with running(local()) as manager:
        llm = ScriptLLM(step(manager, "grow", lambda names: "mcp__s__grown" in names),
                        step(manager, "shrink", lambda names: "mcp__s__echo" not in names),
                        response(calls=[{"name": "mcp__s__echo", "arguments": {"text": "x"}}]), response(content="done"))
        agent, _base = _agent(manager, llm, tmp_path)
        assert agent.run("go") == "done"
        assert "mcp__s__grown" not in llm.tools[0] and "mcp__s__grown" in llm.tools[1]
        assert "mcp__s__echo" in llm.tools[1] and "mcp__s__echo" not in llm.tools[2]


def test_the_model_is_told_which_server_failed_but_not_the_servers_own_words(tmp_path):
    bad = McpServerConfig("bad", command="no-such-program-xyz")
    with running(bad, local("good")) as manager:
        llm = ScriptLLM(response(content="ok"))
        agent, _base = _agent(manager, llm, tmp_path)
        agent.run("go")
        assert r'\"bad\" failed to connect' in llm.requests[0] and "no-such-program" not in llm.requests[0]
        assert "good (" not in llm.requests[0]


def _service(manager):
    publisher = EventPublisher(project_id="project", session_id="session")
    idle = threading.Event()
    idle.set()
    state = SimpleNamespace(
        session_id="session", authorization=SessionAuthorization("session"), status="completed",
        model_name="m", user_goal="", environment="local", execution_mode="sandbox",
        workspace_dir=".", project_root=".", base_commit=None, base_branch=None, branch_name=None, llm_transport="chat",
        lifecycle="open", attachment_records=lambda ids: [], disabled_mcp_servers=[],
    )
    llm = SimpleNamespace(model="m")
    runtime = SimpleNamespace(
        session_state=state, publisher=publisher, interaction_broker=InteractionBroker(publisher),
        event_queue=queue.Queue(), agent_idle=idle, cancellation_event=threading.Event(), llm=llm,
        agent=SimpleNamespace(llm=llm, checkpoint_store=None, continue_run=lambda: None, tool_schemas=[]),
        mcp_manager=manager, resumed=False,
    )
    return SessionService(runtime, shutdown=lambda _: None), runtime


def _show(service, argument=""):
    action = ControlAction("mcp", argument)
    return control_text(action, apply_control(service, action), {})


def test_the_mcp_command_lists_states_reasons_and_what_to_do(tmp_path):
    configs = (
        McpServerConfig("missing", command="no-such-program-xyz"),
        McpServerConfig("typo", problem=f"{tmp_path}/mcp.json: mcpServers.typo: args: must be a list of strings"),
        local("good"),
    )
    with running(*configs) as manager:
        service, _runtime = _service(manager)
        set_locale("en")
        text = _show(service)
        assert "good  connected, 12 tools" in text
        assert "command not found: no-such-program-xyz" in text and "Install the program" in text
        assert "mcpServers.typo: args: must be a list of strings" in text and "Correct this in the file" in text
        assert "good  off in this session" in _show(service, "off good")
        assert "good  connected" in _show(service, "on good")
        set_locale("zh-CN")
        text = _show(service)
        assert "已连接，12 个工具" in text and "安装这个程序" in text and "在文件里改正后" in text
        for wrong in ("off", "restart good"):
            with pytest.raises(ValueError, match="/mcp reconnect NAME"):
                _show(service, wrong)
        with pytest.raises(SessionServiceError, match="unknown MCP server"):
            _show(service, "reconnect nope")
        with pytest.raises(SessionServiceError, match="Correct the file"):
            _show(service, "reconnect typo")


def test_reconnecting_brings_a_repaired_server_back_and_tells_the_page(tmp_path):
    flag = tmp_path / "repaired"
    # Exits until the flag exists, then becomes the real server.
    code = (f"import os,sys,runpy\nif not os.path.exists({str(flag)!r}): sys.exit(4)\n"
            f"sys.argv=['server']; runpy.run_path({str(SERVER)!r}, run_name='__main__')")
    with running(McpServerConfig("s", command=sys.executable, args=["-c", code])) as manager:
        service, runtime = _service(manager)
        assert rows(manager)["s"]["reason"] == "exited"
        _subscriber, inbox = runtime.publisher.subscribe()
        flag.touch()
        # A turn may be running: a server that is down has nothing to interrupt.
        runtime.agent_idle.clear()
        service.reconnect_mcp_server("s")
        assert until(lambda: rows(manager)["s"]["status"] == "connected")
        with pytest.raises(SessionServiceError, match="still executing"):
            service.reconnect_mcp_server("s")

        def states():
            while not inbox.empty():
                item = inbox.get_nowait()
                if item.type == "session.mcp_updated":
                    found.append(item.payload["mcp_servers"][0]["status"])
            return found

        found: list[str] = []
        assert until(lambda: "connected" in states())


def test_the_reconnect_route(tmp_path):
    (tmp_path / "index.html").write_text("<main>Wright</main>")
    with running(local()) as manager:
        service, _runtime = _service(manager)
        web = FakeManager()

        def reconnect(session_id, name):
            assert session_id == "session"
            try:
                return service.reconnect_mcp_server(name)
            except SessionServiceError as exc:
                raise RuntimeManagerError(str(exc)) from exc

        web.reconnect_mcp_server = reconnect
        client = TestClient(create_app(web, BootstrapAuth("bootstrap-secret"), static_dir=tmp_path))
        client.headers["origin"] = "http://testserver"
        path = "/api/v1/sessions/session/mcp/s/reconnect"
        assert client.post(path).status_code == 401
        client.post("/api/v1/auth/exchange", json={"token": "bootstrap-secret"})
        answer = client.post(path)
        assert answer.status_code == 200 and answer.json()["mcp_servers"][0]["name"] == "s"
        assert client.post("/api/v1/sessions/session/mcp/nope/reconnect").status_code == 409


def test_a_project_without_scheduled_runs_does_not_start_the_servers_a_second_time(tmp_path, monkeypatch):
    log = tmp_path / "log"
    launched = []
    monkeypatch.setattr("wright.application.composition.host.launch_job_run", lambda **kwargs: launched.append(kwargs))
    store = AutonomyStore(tmp_path / "tasks.sqlite3", session_id="session-a", workspace_dir=tmp_path)
    host = ApplicationHost(
        workspace_dir=tmp_path, store=store, llm=SimpleNamespace(model="test"), base_tools=[],
        permission_service=local_permission_service(tmp_path), mcp_configs=[local(env={"MCP_TEST_LOG": str(log)})],
    )
    try:
        host.start()
        assert not pids(log)
        for run in ("one", "two"):
            host._launch(run, host.scheduler)
        assert all("mcp__s__echo" in {tool.name for tool in item["base_tools"]} for item in launched) and len(launched) == 2
        assert len(pids(log)) == 1
    finally:
        host.close()
        store.close()
    assert until(lambda: not alive(pids(log)[0]))
