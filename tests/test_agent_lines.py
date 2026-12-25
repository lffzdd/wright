"""How the terminals show delegated agents: one entry each, kept up to date."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from rich.console import Console
from textual.app import App

from wright.domain.model.tool import ToolResult
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.i18n import set_locale
from wright.interfaces.rendering.agents import agent_facts, agent_line, agent_state
from wright.interfaces.rendering.tool import call_line, outcome
from wright.interfaces.tui.blocks import SubagentBlock

RUNNING = {
    "task_id": "a0002dba", "tool_call_id": "call_1", "depth": 1, "status": "running", "steps": 2,
    "task": "Read the tests\nand say what they cover", "title": "", "doing": "read test/rubiks.test.mjs",
}
DONE = {
    **RUNNING, "status": "completed", "steps": 3, "doing": "", "usage": 12_300, "result": "They cover turns.",
    "started_at": 1_798_000_000.0, "ended_at": 1_798_000_009.4,
}


@pytest.fixture(autouse=True)
def _english():
    set_locale("en")
    yield
    set_locale("en")


def _console() -> ConsoleRenderer:
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=160)
    return renderer


def test_a_line_says_what_it_does_now_and_later_what_it_took():
    assert agent_line(RUNNING) == (
        "Agent · Read the tests and say what they cover · running · 2 steps · read test/rubiks.test.mjs"
    )
    assert agent_facts(DONE) == "done · 3 steps · 9s · 12.3k tokens"
    assert "a0002dba" not in agent_line(RUNNING) + agent_line(DONE)


def test_a_line_is_in_the_language_of_the_interface():
    set_locale("zh-CN")
    assert agent_facts(DONE).startswith("已完成 · 3 步")


@pytest.mark.parametrize(("status", "state"), [
    ("pending", "running"), ("running", "running"), ("completed", "done"),
    ("failed", "error"), ("timed_out", "error"), ("cancelled", "error"),
])
def test_each_status_has_a_state_and_words(status, state):
    assert agent_state({"status": status}) == state
    assert "agent.status" not in agent_facts({"status": status})


def test_an_agent_that_never_started_has_no_time():
    assert agent_facts({**DONE, "started_at": None}) == "done · 3 steps · 12.3k tokens"


@pytest.mark.anyio
async def test_the_fullscreen_card_follows_the_agent():
    class Host(App):
        def compose(self):
            yield SubagentBlock(RUNNING)

    app = Host()
    async with app.run_test():
        card = app.query_one(SubagentBlock)
        assert card.has_class("running")
        card.apply(DONE)
        assert card.has_class("done") and not card.has_class("running")
        assert "They cover turns." in card._body.content.plain


def test_the_console_keeps_the_agent_on_the_card_of_its_call():
    renderer = _console()
    renderer.on_tool_call(SimpleNamespace(id="call_1", name="spawn_agent", arguments={"task": RUNNING["task"]}))
    renderer.on_agent_event(RUNNING)
    assert renderer._console.file.getvalue() == ""
    renderer._console.print(renderer._tool_card(renderer._tools[0]))
    assert "running · 2 steps · read test/rubiks.test.mjs" in renderer._console.file.getvalue()


def test_the_console_says_when_an_agent_in_the_background_ends():
    renderer = _console()
    renderer.on_agent_event(RUNNING)
    assert renderer._console.file.getvalue() == ""
    renderer.on_agent_event(DONE)
    assert renderer._console.file.getvalue().count("Read the tests") == 1


def test_an_agents_answer_reads_as_an_answer_and_not_as_data():
    data = {
        "agent_task_id": "a0002c3eaa1", "status": "completed", "terminal": True, "depth": 1, "result": "They cover turns.",
        "usage": {"prompt_tokens": 8642, "completion_tokens": 205, "total_tokens": 8847}, "steps_used": 2,
    }
    shown = outcome("spawn_agent", data)
    assert shown.summary == "done · 2 steps · 8.8k tokens"
    assert shown.detail.plain == "They cover turns." and shown.quiet
    assert call_line("spawn_agent", {"task": "Read it all", "title": "Test coverage"}) == "Agent Test coverage"


def test_the_console_says_once_how_the_agent_of_a_call_ended():
    renderer = _console()
    call = SimpleNamespace(id="call_1", name="spawn_agent", arguments={"task": "long words", "title": "Test coverage"})
    renderer.on_tool_call(call)
    renderer.on_agent_event(DONE)
    renderer.on_tool_result(call, ToolResult(ok=True, data={
        "agent_task_id": "a0002dba", "status": "completed", "result": "They cover turns.", "steps_used": 3,
    }))
    renderer.on_turn_ended("completed")
    said = renderer._console.file.getvalue()
    assert said.strip() == "✓ Agent · Test coverage · done · 3 steps · 9s · 12.3k tokens"
