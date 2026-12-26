"""Answering an approval in ``--ui cli``: what counts as an answer, and what never does."""

from __future__ import annotations

import io
import threading
import time
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from wright.application.session_runtime.errors import SessionClosedError
from wright.interfaces.cli import prompter as module
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.cli.prompter import ConsolePrompter
from wright.interfaces.cli.screen import Screen
from wright.interfaces.i18n import set_locale
from wright.interfaces.interaction import InteractionHub

CHOICES = [
    {"id": ident, "label": ident, "scope": "", "persistence": "", "lifetime": "once"}
    for ident in ("allow_once", "allow_session_rule", "deny")
]
REQUEST = {"tool_name": "write", "subject": "a.py", "choices": CHOICES}


@pytest.fixture
def terminal(monkeypatch):
    """A prompter reading from a pipe that counts as a person's terminal."""
    set_locale("en")
    monkeypatch.setattr(module, "is_terminal", lambda: True)
    monkeypatch.setattr(module, "_TYPING_PAUSE", 0.1)
    asking, ask = threading.Event(), module._ask
    menus: list[list[str]] = []

    def tell_and_ask(*args):
        asking.set()  # what was typed before has been dropped
        if menu := args[3]:
            menus.append([answer for answer, _detail in menu.rows])
        return ask(*args)

    monkeypatch.setattr(module, "_ask", tell_and_ask)
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=120)
    with create_pipe_input() as keys, create_app_session(input=keys, output=DummyOutput()):
        typing: list[threading.Thread] = []
        yield SimpleNamespace(
            keys=keys, prompter=ConsolePrompter(renderer), said=lambda: renderer._console.file.getvalue(), typing=typing,
            asking=asking, menus=menus,
        )
        # A late key would go to the next test's pipe, which may get the same file descriptor.
        asking.set()
        for thread in typing:
            thread.join()


def _type(terminal, *texts, answering=True, pause=0.1):
    """Type ``texts``: as answers once Wright asks, or at once whatever it is doing."""

    def write() -> None:
        if answering:
            terminal.asking.wait()
        for text in texts:
            terminal.keys.send_text(text)
            time.sleep(pause)

    thread = threading.Thread(target=write, daemon=True)
    terminal.typing.append(thread)
    thread.start()


@pytest.mark.parametrize(("typed", "answer"), [
    ("1\r", "allow_once"), ("2\r", "allow_session_rule"), ("Y\r", "allow_once"), ("n\r", "deny"), ("deny\r", "deny"),
])
def test_a_clear_answer_is_taken(terminal, typed, answer):
    _type(terminal, typed)
    assert terminal.prompter.collect_permission(REQUEST) == answer
    assert "Not an answer" not in terminal.said()


@pytest.mark.parametrize("unclear", ["please also run the tests", "4", "0", "yes, but not there", "allow"])
def test_an_unclear_answer_asks_again_and_says_what_is_accepted(terminal, unclear):
    _type(terminal, f"{unclear}\r", "2\r")
    assert terminal.prompter.collect_permission(REQUEST) == "allow_session_rule"
    assert terminal.said().count("Type a number from 1 to 3, y to allow once, or n to refuse") == 1


def test_the_other_answers_are_shown_when_asked_for(terminal):
    more = [{**CHOICES[0], "id": ident, "label": ident} for ident in ("allow_user_rule", "allow_user_sandbox_network")]
    choices = [CHOICES[0], {**CHOICES[1], "lifetime": "session"}, *more, CHOICES[2]]
    _type(terminal, "5\r", "4\r", "5\r")
    assert terminal.prompter.collect_permission({**REQUEST, "choices": choices}) == "allow_user_sandbox_network"
    assert "Type a number from 1 to 4" in terminal.said()
    before, *_again, after = terminal.menus
    assert before[3] == "More options…" and not any("all projects" in answer for answer in before)
    assert "all projects" in after[3]


UP, DOWN = "\x1b[A", "\x1b[B"


@pytest.mark.parametrize(("typed", "answer"), [
    (("\r",), "allow_once"), ((DOWN, "\r"), "allow_session_rule"), ((UP, "\r"), "deny"), (("3", UP, "\r"), "allow_session_rule"),
])
def test_the_arrows_choose_and_enter_takes_the_marked_answer(terminal, typed, answer):
    _type(terminal, *typed)
    assert terminal.prompter.collect_permission(REQUEST) == answer
    assert "Allow this? " in terminal.said()  # the menu is gone; what was chosen stays


@pytest.mark.parametrize(("typed", "answer"), [
    (("\r",), "red"), ((DOWN, "\r"), "blue"), (("2\r",), "blue"), (("green\r",), "green"),
])
def test_a_question_is_answered_from_its_options_or_in_other_words(terminal, typed, answer):
    _type(terminal, *typed)
    assert terminal.prompter.collect_user({"question": "Which color?", "options": ["red", "blue"]}) == answer


def test_y_is_no_answer_when_allowing_once_is_not_offered(terminal):
    _type(terminal, "y\r", "n\r")
    assert terminal.prompter.collect_permission({**REQUEST, "choices": CHOICES[1:]}) == "deny"
    assert "Type a number from 1 to 2, or n to refuse" in terminal.said()


@pytest.mark.parametrize("key", ["\x03", "\x04"])
def test_interrupt_and_end_of_input_refuse_also_after_an_unclear_answer(terminal, key):
    _type(terminal, "what?\r", key)
    assert terminal.prompter.collect_permission(REQUEST) == "deny"


def test_closed_input_refuses(terminal):
    terminal.keys.close()
    assert terminal.prompter.collect_permission(REQUEST) == "deny"


def test_without_a_person_an_unclear_answer_refuses_instead_of_asking_again(terminal, monkeypatch):
    monkeypatch.setattr(module, "is_terminal", lambda: False)
    _type(terminal, "hello\r", "1\r")
    assert terminal.prompter.collect_permission(REQUEST) == "deny"


def test_text_typed_before_the_request_does_not_answer_it(terminal):
    terminal.keys.send_text("1\r")
    _type(terminal, "n\r")
    assert terminal.prompter.collect_permission(REQUEST) == "deny"


def test_the_rest_of_a_sentence_does_not_answer_a_request_that_appears_meanwhile(terminal, monkeypatch):
    # Each key follows the last one sooner than a person who has read the request would answer.
    monkeypatch.setattr(module, "_TYPING_PAUSE", 1.0)  # a busy machine may delay a key
    _type(terminal, *"no, use option 1", "\r", answering=False, pause=0.03)
    _type(terminal, "3\r")
    assert terminal.prompter.collect_permission(REQUEST) == "deny"
    assert "Not an answer" not in terminal.said()


def test_text_typed_before_a_question_does_not_answer_it(terminal):
    terminal.keys.send_text("old text\r")
    _type(terminal, "\r", "blue\r")
    assert terminal.prompter.collect_user({"question": "Which color?"}) == "blue"


def test_a_cancelled_request_closes_its_prompt(terminal):
    """Otherwise the next message would be taken for an answer, and asked again forever."""
    hub = InteractionHub()
    answers: list[object] = []
    agent = threading.Thread(target=lambda: answers.append(hub.request("permission", REQUEST)))
    agent.start()
    while (request := hub.poll()) is None:
        time.sleep(0.01)
    responses: list[object] = []
    controller = CliInputController(
        service=SimpleNamespace(respond_interaction=lambda *args: responses.append(args)),
        agent_idle=threading.Event(), prompter=terminal.prompter, hub=hub,
    )
    threading.Timer(0.5, hub.cancel_pending).start()
    controller.fulfill(request)
    agent.join(2)
    assert answers == ["deny"] and responses == []


def test_an_answer_that_comes_as_the_session_closes_does_not_end_the_input(terminal):
    def closed(*_args):
        raise SessionClosedError("session is closed")

    request = SimpleNamespace(kind="permission", payload=REQUEST, request_id="r", done=threading.Event())
    _type(terminal, "1\r")
    CliInputController(
        service=SimpleNamespace(respond_interaction=closed), agent_idle=threading.Event(), prompter=terminal.prompter,
    ).fulfill(request)


def test_a_request_keeps_the_message_being_typed(terminal):
    """The interrupted prompt closes at once, and its text is there again afterwards."""
    from prompt_toolkit import PromptSession

    from wright.interfaces.interaction import PROMPT_INTERRUPTED

    renderer = SimpleNamespace(show_submitted_input=lambda *_a, **_k: None, screen=Screen())
    controller = CliInputController(service=None, agent_idle=threading.Event(), renderer=renderer)
    controller._prompt_session = PromptSession()
    _type(terminal, "half a mess", answering=False)
    threading.Timer(0.8, controller.interrupt_main_prompt).start()
    started = time.monotonic()
    assert controller.read_main_input() is PROMPT_INTERRUPTED
    assert time.monotonic() - started < 2
    _type(terminal, "age\r", answering=False)
    assert controller.read_main_input() == "half a message"


def test_the_end_of_piped_input_lets_the_work_finish(monkeypatch):
    monkeypatch.setattr("wright.interfaces.cli.input.is_terminal", lambda: False)
    def ended(*_args, **_kwargs):
        raise EOFError

    monkeypatch.setattr("wright.interfaces.cli.input.main_prompt", lambda *_args: None)
    monkeypatch.setattr("wright.interfaces.cli.input.prompt", ended)
    closed = threading.Event()
    service = SimpleNamespace(busy=True, close=lambda **_kwargs: closed.set())
    idle = threading.Event()
    controller = CliInputController(service=service, agent_idle=idle, renderer=SimpleNamespace())
    controller.start()
    assert not closed.wait(0.4)
    service.busy = False
    idle.set()
    assert closed.wait(2)
