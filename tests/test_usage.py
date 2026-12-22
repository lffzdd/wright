from io import StringIO

import pytest
from rich.console import Console

from tests.responses import response
from wright.application.composition.agent_factory import create_agent
from wright.application.memory.llm_util import metered_events
from wright.application.session_runtime.publisher import open_session_events
from wright.domain.model.llm import UsageRecord
from wright.domain.model.llm.events import UsageEvent
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy.verifier import Verifier
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.rendering.silent import SilentRenderer
from wright.interfaces.rendering.subscriber import RendererEventSubscriber
from wright.utils.token_counter import estimate_message_tokens


class Capture(SilentRenderer):
    def __init__(self):
        self.requests = []
        self.summaries = []

    def on_usage(self, *args):
        self.requests.append(args)

    def on_usage_summary(self, *args):
        self.summaries.append(args)


def test_usage_after_tool_results_and_verifier(tmp_path):
    class LLM:
        context_limit = 10000
        calls = 0

        def __call__(self, messages, **kwargs):
            self.calls += 1
            yield UsageEvent({'prompt_tokens': 5, 'completion_tokens': 1})
            yield UsageEvent({'prompt_tokens': 100, 'completion_tokens': 20})
            yield response(calls=[{'name': 'read', 'arguments': {}}]) if self.calls == 1 else response(content='done')

    session = Session.create('test', tmp_path)
    renderer = Capture()
    events = open_session_events(session)
    events.publisher.add_listener(RendererEventSubscriber(renderer))
    tool = Tool('read', 'read', {'type': 'object', 'properties': {}}, lambda args, runtime: ToolResult.success('x' * 400))
    agent = create_agent(LLM(), [tool], session, events, verifier=Verifier())
    assert agent.run('test') == 'done'
    assert len(renderer.requests) == 2  # Intermediate snapshots do not print twice.
    assert renderer.summaries == [(200, 40, 240)]
    # The fake provider has no price table, so the request counts as unpriced.
    assert session.last_usage == UsageRecord(100, 20, 120, unpriced_requests=1)
    assert session.context_tokens == sum(
        estimate_message_tokens(record.message)
        for record in session.message_records
    )


def test_task_totals_include_descendants_once_and_survive_resume(tmp_path):
    session = Session.create('old', tmp_path)
    session.add_usage(UsageRecord(90, 10, 100))
    session.begin_user_turn('new')
    session.add_usage(UsageRecord(10, 5, 15))
    plane = session.control_plane
    parent = None
    for depth in (1, 2):
        task = plane.begin_task(root_turn_id=session.agent_root_turn_id, parent_id=parent,
            tool_call_id=str(depth), depth=depth, task='child', requested_steps=1)
        plane.add_usage(task.id, 20, 3, 23)
        parent = task.id
    assert session.task_usage() == UsageRecord(50, 11, 61)
    store = FileSessionRepository(tmp_path / 'checkpoints')
    store.save(session)
    restored = store.load(session.session_id)
    assert restored.task_usage() == UsageRecord(50, 11, 61)
    restored.append_message({'role': 'user', 'content': 'new'})
    restored.begin_user_turn('next')
    assert restored.task_usage() == UsageRecord()


def test_metered_failure_keeps_last_snapshot():
    def events():
        yield UsageEvent({'prompt_tokens': 2, 'completion_tokens': 1})
        yield UsageEvent({'prompt_tokens': 8, 'completion_tokens': 3})
        raise RuntimeError('stream failed')

    recorded = []
    with pytest.raises(RuntimeError):
        list(metered_events(events(), recorded.append))
    assert recorded == [UsageRecord(8, 3, 11, unpriced_requests=1)]


def test_console_labels_and_unknown_usage():
    renderer = ConsoleRenderer()
    output = StringIO()
    renderer._console = Console(file=output, width=200, color_system=None)
    renderer.on_usage(None, None, None, 1000)
    renderer.on_usage_summary(200, 30, 230)
    text = output.getvalue()
    assert "tokens this request" in text and "input ?" in text
    assert "tokens this task (reported)" in text
    assert '预计占用' not in text


def test_console_tool_result_labels_the_tool():
    renderer = ConsoleRenderer()
    output = StringIO()
    renderer._console = Console(file=output, width=200, color_system=None)
    call = ToolCall("ls", {"directory": "."}, "c1")
    renderer.on_tool_result(call, ToolResult.success({"entries": [{"name": "a.py"}]}))
    renderer.on_tool_result(call, ToolResult.fail("not found"))
    text = output.getvalue()
    assert "ls" in text
    assert "工具结果" not in text
    assert "not found" in text


def test_console_streams_then_panels_the_final_answer():
    renderer = ConsoleRenderer()
    output = StringIO()
    renderer._console = Console(file=output, width=200, color_system=None)
    renderer.on_content_delta("hello world")
    assert output.getvalue() == ""
    renderer.on_final("hello world")
    text = output.getvalue()
    assert text.count("hello world") == 1
    assert "╭" in text or "┌" in text  # older Windows consoles get square corners


def test_console_tool_card_settles_once():
    renderer = ConsoleRenderer()
    output = StringIO()
    renderer._console = Console(file=output, width=200, color_system=None)
    call = ToolCall("ls", {"directory": "."}, "c1")
    renderer.on_tool_call(call)
    assert output.getvalue() == ""
    renderer.on_tool_result(call, ToolResult.success({"entries": [{"name": "a.py"}]}))
    text = output.getvalue()
    assert "ls" in text
    assert "🔧" not in text
    assert "╭" in text or "┌" in text  # older Windows consoles get square corners


def test_console_panels_final_answer_when_nothing_was_streamed():
    renderer = ConsoleRenderer()
    output = StringIO()
    renderer._console = Console(file=output, width=200, color_system=None)
    renderer.on_final("hook denied")
    text = output.getvalue()
    assert "hook denied" in text
    assert "╭" in text or "┌" in text  # older Windows consoles get square corners


def test_console_reports_completion_rejection():
    renderer = ConsoleRenderer()
    output = StringIO()
    renderer._console = Console(file=output, width=200, color_system=None)
    renderer.on_completion_rejected([
        type("Issue", (), {"message": "计划未完成"})()
    ])
    text = output.getvalue()
    assert "Completion check failed" in text
    assert "计划未完成" in text


def test_console_live_takes_a_snapshot_not_a_callback(monkeypatch):
    captured: dict = {}

    class FakeLive:
        def __init__(self, renderable=None, **kwargs):
            captured["renderable"] = renderable
            captured["get_renderable"] = kwargs.get("get_renderable")
            captured["updates"] = []

        def start(self):
            captured["started"] = True

        def update(self, renderable, *, refresh=False):
            captured["updates"].append(renderable)

        def stop(self):
            captured["stopped"] = True

    monkeypatch.setattr("wright.interfaces.cli.console_renderer.Live", FakeLive)
    renderer = ConsoleRenderer()
    renderer._can_live = lambda: True
    renderer.on_content_delta("hello")
    assert captured.get("started")
    assert captured["get_renderable"] is None
    assert captured["renderable"] is not None
    renderer.on_content_delta(" world")
    assert captured["updates"]


def test_checkpoint_requires_explicit_task_usage_boundary(tmp_path):
    import pytest

    from wright.domain.model.session.errors import CheckpointError
    from wright.infrastructure.persistence.session.codec import (
        _deserialize_session,
        _serialize_session,
    )

    session = Session.create("task", tmp_path)
    session.begin_user_turn("task")
    payload = _serialize_session(session)
    del payload["session"]["task_usage_start"]
    with pytest.raises(CheckpointError, match="task_usage_start"):
        _deserialize_session(payload)


def test_runtime_event_summary_waits_for_memory_finalization(tmp_path):
    class LLM:
        context_limit = 10000

        def __call__(self, messages, **kwargs):
            yield UsageEvent({'prompt_tokens': 100, 'completion_tokens': 20})
            yield response(content='done')

    class Memory:
        def instructions(self):
            return ''

        def project_system_prompt(self, system_prompt):
            return system_prompt

        def finalize_turn(self, session, answer, *, extract_semantic, termination_reason=None):
            self.usage_observer(UsageRecord(30, 10, 40))
            return {'episode_id': 'episode'}

    session = Session.create('task', tmp_path)
    session.begin_user_turn('task')
    renderer = Capture()
    events = open_session_events(session)
    events.publisher.add_listener(RendererEventSubscriber(renderer))
    agent = create_agent(LLM(), [], session, events, memory=Memory())
    assert agent.run_runtime_event({
        'type': 'agent_completed',
        'task': {'root_turn_id': session.agent_root_turn_id},
    }) == 'done'
    assert renderer.summaries == [(130, 30, 160)]
