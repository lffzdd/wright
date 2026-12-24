"""The plain console while Wright works: one writer, and a line that can be typed on all the time."""

import io
import threading
import time
from types import SimpleNamespace

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console
from rich.text import Text

from wright.application.session_runtime.publisher import EventPublisher
from wright.domain.model.session.user_command import new_user_command_id
from wright.domain.model.tool import ToolCall, ToolResult
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.cli.screen import Screen
from wright.interfaces.i18n import set_locale
from wright.interfaces.rendering.subscriber import RendererEventSubscriber


@pytest.fixture
def turn():
    set_locale("en")
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=80, color_system=None)
    publisher = EventPublisher(project_id="p", session_id="s")
    publisher.add_listener(RendererEventSubscriber(renderer))
    publisher.publish("turn.started", {"prompt": "hi"}, turn_id="t")
    return SimpleNamespace(
        renderer=renderer, publish=publisher.publish, printed=lambda: renderer._console.file.getvalue(),
        shown=lambda height=24: Text.from_ansi(renderer.draw(80, height)).plain,
    )


# --- what is still changing


def test_it_shows_what_goes_on_and_for_how_long(turn):
    assert "Thinking…  ·  0s" in turn.shown()
    turn.publish("content.delta", {"piece": "The answer"}, turn_id="t")
    assert "The answer" in turn.shown() and "Writing…" in turn.shown()
    call = {"call_id": "c", "name": "shell", "arguments": {"command": "make"}}
    turn.publish("tool.planned", call, turn_id="t")
    turn.publish("tool.output", {**call, "output": "compiling\n"}, turn_id="t")
    assert "$ make" in turn.shown() and "compiling" in turn.shown() and "Running…" in turn.shown()
    assert turn.printed().split() == ["The", "answer"]
    turn.renderer.show_stopping()
    assert "Stopping…" in turn.shown()


def test_only_the_end_of_a_long_answer_is_shown_until_it_is_finished(turn):
    turn.renderer.on_content_delta("\n".join(f"- line {index}" for index in range(100)))
    shown = turn.shown(24)
    assert "line 99" in shown and "line 50" not in shown
    assert len(shown.splitlines()) < 24
    turn.renderer.on_final("\n".join(f"- line {index}" for index in range(100)))
    printed = turn.printed().splitlines()
    assert " • line 0" in printed and printed.count(" • line 99") == 1


def test_a_stopped_answer_is_printed_once_and_the_end_is_told(turn):
    turn.publish("content.delta", {"piece": "Half an answer"}, turn_id="t")
    turn.renderer.show_stopping()
    assert turn.printed() == ""
    turn.publish("turn.cancelled", {}, turn_id="t")
    assert turn.printed().split("\n") == ["", "Half an answer", "", "Stopped.", ""]
    assert turn.shown() == ""


def test_a_stopped_turn_tells_its_cost_after_the_word_that_it_stopped(turn):
    turn.renderer.show_stopping()
    turn.publish("usage.task", {"prompt_tokens": 20_000, "completion_tokens": 500, "total_tokens": 20_500}, turn_id="t")
    turn.publish("turn.cancelled", {}, turn_id="t")
    assert turn.printed().split("\n") == ["", "Stopped.", "0s  ·  20.5k tokens", ""]


def test_a_turn_has_one_line_on_its_cost(turn):
    turn.publish("usage.request", {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None}, turn_id="t")
    assert turn.printed() == ""
    usage = {"prompt_tokens": 20_000, "completion_tokens": 500, "total_tokens": 20_500}
    turn.publish("usage.task", usage, turn_id="t")
    assert turn.printed().strip() == "0s  ·  20.5k tokens"


def test_a_command_of_ones_own_outlasts_the_turn(turn):
    call = ToolCall("shell", {"command": "npm run dev"}, new_user_command_id())
    turn.renderer.on_tool_call(call)
    turn.publish("turn.completed", {}, turn_id="t")
    assert turn.printed() == "" and "npm run dev" in turn.shown()
    turn.renderer.on_tool_result(call, ToolResult.success({"stdout": "bye"}))
    assert turn.printed().count("npm run dev") == 1 and turn.shown() == ""


# --- the one writer


class Output(DummyOutput):
    def __init__(self):
        self.done = []

    def write_raw(self, data):
        self.done.append(data)

    def erase_down(self):
        self.done.append("erase")


def test_what_is_printed_while_typing_goes_above_the_line_and_keeps_it():
    output = Output()
    with create_pipe_input() as keys, create_app_session(input=keys, output=output):
        screen, open_now = Screen(), threading.Event()
        screen.write("before\n")
        assert output.done == ["before\n"]

        def work():
            assert open_now.wait(5)
            keys.send_text("half ")
            screen.write("news\n")
            deadline = time.monotonic() + 5
            while "news\n" not in output.done and time.monotonic() < deadline:
                time.sleep(0.01)
            keys.send_text("done\r")

        worker = threading.Thread(target=work)
        worker.start()
        with screen.line() as begun:
            def pre_run():
                begun()
                open_now.set()

            assert PromptSession().prompt(screen.above("> "), pre_run=pre_run) == "half done"
        worker.join()
        assert output.done[output.done.index("news\n") - 1] == "erase"  # the line was taken away first
        screen.write("after\n")
        assert output.done[-1] == "after\n"


def test_nothing_is_lost_when_the_line_is_left_meanwhile():
    output = Output()
    with create_pipe_input() as keys, create_app_session(input=keys, output=output):
        screen = Screen()
        with screen.line() as begun:
            def pre_run():
                begun()
                screen.write("late\n")  # from the line's own thread: must not wait for it

            keys.send_text("x\r")
            PromptSession().prompt("> ", pre_run=pre_run)
        assert output.done.count("late\n") == 1


def test_the_line_is_drawn_again_only_while_something_changes():
    drawn = []
    preview = SimpleNamespace(moving=True, draw=lambda width, height: drawn.append((width, height)) or "working\n")
    with create_pipe_input() as keys, create_app_session(input=keys, output=DummyOutput()):
        def leave():
            time.sleep(0.5)
            preview.moving = False
            time.sleep(0.3)
            preview.count = len(drawn)
            time.sleep(0.3)
            preview.later = len(drawn)
            keys.send_text("\r")

        threading.Thread(target=leave, daemon=True).start()
        screen = Screen(preview)
        with screen.line() as begun:
            PromptSession().prompt(screen.above("> "), pre_run=begun)
    assert preview.count > 4 and preview.later == preview.count
