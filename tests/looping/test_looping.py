import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.session.dispatch import dispatch_slash
from wright.application.session_runtime.loops import (
    LoopError,
    SessionLoopRegistry,
    parse_interval,
    parse_loop_command,
    short_interval,
)
from wright.domain.gateway.tool_capabilities import RunScope, ToolCapabilities
from wright.domain.model.session import Session
from wright.domain.model.tool_runtime import ToolRuntime
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.infrastructure.tools.loop_tools import manage_loop_tool
from wright.interfaces.i18n import present, set_locale


def _final(answer):
    return response(content=answer, calls=[])


class ScriptLLM:
    context_limit = 128_000

    def __init__(self, answers):
        self.answers = list(answers)

    def __call__(self, messages, **kwargs):
        yield event(_final(self.answers.pop(0)))


def _registry(min_interval=0.05, idle=None):
    events = queue.Queue()
    if idle is None:
        idle = threading.Event()
        idle.set()
    registry = SessionLoopRegistry(
        events, idle, min_interval=min_interval, max_loops=20
    )
    return events, idle, registry


def test_loop_tick_uses_runtime_event_without_resetting_goal_or_plan(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session = Session.create("keep this goal", workspace)
    events, _idle, registry = _registry()
    agent = create_agent(
        ScriptLLM(["initial answer", "loop result"]),
        [],
        session,
    )
    assert agent.run("keep this goal") == "initial answer"
    session.plan_manager.apply_steps([{"title": "watch ci", "status": "pending"}], objective="ship")
    original_plan = session.plan_manager.snapshot()

    registry.start()
    try:
        created = registry.create(prompt="check deploy", interval_seconds=0.05)
        event_type, loop_id = events.get(timeout=10)
        assert event_type == "LOOP_DUE"
        assert loop_id == created.id
        record = registry.begin_tick(str(loop_id))
        assert record is not None and record.tick_count == 1
        result = agent.run_runtime_event(registry.runtime_event(record))
        registry.finish_tick(str(loop_id))
    finally:
        registry.close()

    assert result == "loop result"
    assert session.current_goal() == "keep this goal"
    assert session.plan_manager.snapshot() == original_plan
    payload = json.loads(session.wire_messages()[-2]["content"])
    event = payload["runtime_event"]
    assert event["type"] == "loop_due"
    assert event["loop"]["id"] == created.id
    assert event["loop"]["prompt"] == "check deploy"
    assert event["loop"]["tick"] == 1


def test_busy_agent_coalesces_missed_loop_ticks():
    idle = threading.Event()
    events, _, registry = _registry(idle=idle)
    registry.start()
    try:
        registry.create(prompt="poll ci", interval_seconds=0.05)
        time.sleep(0.25)
        assert events.empty()
        idle.set()
        event_type, loop_id = events.get(timeout=10)
        assert event_type == "LOOP_DUE"
        time.sleep(0.2)
        assert events.empty()
        record = registry.begin_tick(str(loop_id))
        assert record is not None and record.tick_count == 1
    finally:
        registry.close()


def test_close_stops_loop_thread():
    _events, _idle, registry = _registry()
    registry.start()
    registry.create(prompt="ping", interval_seconds=0.05)
    thread = registry._thread
    assert thread is not None and thread.is_alive()
    registry.close()
    thread.join(timeout=1)
    assert not thread.is_alive()
    assert not any(
        item.is_alive() and item.name == "wright-session-loop"
        for item in threading.enumerate()
    )


def test_loop_rejects_short_interval_and_capacity():
    _events, _idle, registry = _registry(min_interval=5)
    with pytest.raises(LoopError, match=">= 5"):
        registry.create(prompt="too fast", interval_seconds=4)
    for index in range(20):
        registry.create(prompt=f"job {index}", interval_seconds=5)
    with pytest.raises(LoopError, match="at most 20"):
        registry.create(prompt="one more", interval_seconds=5)

    runtime = ToolRuntime(capabilities=ToolCapabilities(
        RunScope(""), loop_registry=registry,
    ))
    failed = manage_loop_tool.call(
        {"action": "create", "interval_seconds": 1, "prompt": "nope"},
        runtime,
    )
    assert not failed.ok
    assert ">= 5" in failed.err


def test_loop_state_is_absent_from_checkpoint(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session = Session.create("goal", workspace)
    _events, _idle, registry = _registry()
    created = registry.create(
        name="secret-loop-name",
        prompt="UNIQUE_LOOP_PROMPT_xyz",
        interval_seconds=0.05,
    )
    store = FileSessionRepository(tmp_path / "checkpoints")
    path = store.save(session)
    text = path.read_text(encoding="utf-8")
    assert created.id not in text
    assert "secret-loop-name" not in text
    assert "UNIQUE_LOOP_PROMPT_xyz" not in text
    store.load(session.session_id)
    registry.close()


def test_parse_loop_command_and_interval_units():
    assert parse_interval("30s") == 30
    assert parse_interval("5m") == 300
    assert parse_interval("2h") == 7200
    assert parse_loop_command("/loop list") == ("list", None)
    action, payload = parse_loop_command("/loop 10s check deploy")
    assert action == "create"
    assert payload == (10.0, "check deploy")
    action, loop_id = parse_loop_command("/loop stop loop_ab12")
    assert action == "stop" and loop_id == "loop_ab12"
    assert parse_loop_command("/loop") == ("list", None)  # nothing else could be meant
    with pytest.raises(ValueError, match="Usage:"):
        parse_loop_command("/loop 5m")
    assert [short_interval(seconds) for seconds in (45, 90, 300, 7200, 86400)] == ["45s", "90s", "5m", "2h", "1d"]


def _typed():
    """A session for typed commands, its loops, and what it says to the person."""
    _events, _idle, registry = _registry(min_interval=5)
    said = []
    return SimpleNamespace(
        services=SimpleNamespace(loop_registry=registry, job_scheduler=None),
        event_renderer=SimpleNamespace(
            on_system_notice=lambda text, code="", params=None: said.append(present(code, params, fallback=text))),
    ), registry, said


@pytest.mark.parametrize(("text", "shown"), [
    ("/loop", "没有正在运行的循环。用 /loop 5m 要做的事 创建一个。"),
    ("/loop 5m", "用法：/loop 5m 要做的事  |  /loop list  |  /loop stop ID"),
    ("/loop soon check", "soon 不是有效的间隔。写成 30s、5m 或 2h 这样。"),
    ("/loop 1s check", "间隔至少要 5s。"),
    ("/loop stop nope", "没有循环 nope。用 /loop list 查看正在运行的循环。"),
    ("/event", "用法：/event 名称 [JSON 对象]"),
    ("/event deploy {", '事件名称后面要写 JSON 对象，例如 {"key": 1}。'),
    ("/event deploy", "这个会话不能用 /event。"),
])
def test_what_a_command_answers_is_in_the_language_of_the_person(text, shown):
    set_locale("zh-CN")
    rt, registry, said = _typed()
    assert dispatch_slash(text, rt)
    assert said == [shown]
    registry.close()


def test_a_loop_says_how_to_stop_it():
    set_locale("en")
    rt, registry, said = _typed()
    dispatch_slash("/loop 5m check the build", rt)
    dispatch_slash("/loop", rt)
    loop_id = registry.list_loops()[0].id
    assert said == [
        f"Loop {loop_id} runs every 5m: check the build\nTo stop it: /loop stop {loop_id}",
        f"  {loop_id}  every 5m  ·  ran 0 times  ·  check the build",
    ]
    registry.close()
