"""Going back to a session that stayed open, in the TUI and the console."""

from __future__ import annotations

import argparse
import asyncio
import io
import queue
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest
from rich.console import Console

from tests.model_helpers import use_local_provider
from tests.responses import response
from wright.application.composition import runtime as assembly
from wright.application.composition.stores import project_session_links
from wright.application.lifecycle import LifecycleManager
from wright.application.session import directory as directory_module
from wright.application.session.directory import SessionDirectory
from wright.domain.model.llm.events import ContentDelta
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.cli.repl import Repl
from wright.interfaces.i18n import set_locale
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.rendering.attach import attach_renderer, rejoin_renderer
from wright.interfaces.tui import modals
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.messages import StreamRefresh, SystemNotice, TaskUsage
from wright.interfaces.tui.modals import AskUserModal, ResumeModal
from wright.interfaces.tui.renderer import TUIRenderer


class Model:
    """Answers each request by its last message; ``release`` lets a held answer finish."""

    model = "offline"
    transport_name = "chat"
    context_limit = 128_000

    def __init__(self) -> None:
        self.release = threading.Event()

    def __call__(self, messages, **kwargs):
        if kwargs.get("response_format") == {"type": "json_object"}:
            yield response(content='{"declined":[],"facts":[]}')
            return
        last = messages[-1]
        text = str(last.get("content") or "")
        if last["role"] == "tool":
            yield response(content=f"noted {'blue' if 'blue' in text else 'nothing'}")
        elif "ask me" in text:
            yield response(content="Let me ask.", calls=[{"name": "ask_user", "arguments": {"question": "Which color?"}}])
        elif "slow" in text:
            yield ContentDelta("half of ")
            assert self.release.wait(10)
            yield ContentDelta("the answer")
            yield response(content="half of the answer")
        else:
            said = next(word for word in ("earlier", "queued", "hello") if word in text)
            yield response(content=f"answer to {said}")


@pytest.fixture
def model(monkeypatch, tmp_path):
    set_locale("en")
    monkeypatch.setattr(modals, "_TYPING_PAUSE", 0)  # these tests type at once
    fake = Model()
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    use_local_provider(monkeypatch, models=("offline",))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assembly, "load_env", lambda: None)
    monkeypatch.setattr(assembly, "LLMClient", lambda **_: fake)
    monkeypatch.setattr("wright.application.composition.project_mcp.load_mcp_configs", lambda *_args, **_options: [])
    monkeypatch.setattr(assembly, "optional_knowledge_tools", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        assembly, "load_lifecycle_manager", lambda *a, **k: LifecycleManager("test"),
    )
    return fake


@pytest.fixture
def directory(model, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    # Sessions in one checkout take turns; a worktree lets two work at once.
    for command in (("init", "-q"), ("commit", "-q", "--allow-empty", "-m", "start")):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *command], cwd=root, check=True,
        )
    opened = SessionDirectory(root, base_args=argparse.Namespace())
    yield opened
    model.release.set()
    opened.shutdown()


@pytest.fixture
def tui(directory):
    first = directory.open(environment="local", interaction_broker=InteractionHub())
    renderer = TUIRenderer()
    listener = attach_renderer(first.publisher, renderer, session=first.runtime.session_state)
    return WrightTUI(
        first.runtime, renderer=renderer, service=first.service, directory=directory, listener_id=listener,
    )


async def _until(pilot, condition, message="condition"):
    deadline = time.monotonic() + 8
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {message}"
        await pilot.pause()
        await asyncio.sleep(0.01)
    await pilot.pause()


async def _say(pilot, text):
    pilot.app.query_one("#composer").set_text(text)
    await pilot.press("enter")
    await pilot.pause()


def _blocks(app) -> list[str]:
    shown = []
    for block in app.query_one("#transcript").children:
        console = Console(file=io.StringIO(), width=200)
        console.print(getattr(block, "content", type(block).__name__))
        shown.append(console.file.getvalue())
    return shown


def _count(app, text) -> int:
    return sum(text in block for block in _blocks(app))


# --- TUI


@pytest.mark.anyio
async def test_past_tools_stand_above_the_answer_they_led_to(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service.session_id
        await _say(pilot, "ask me")
        await _until(pilot, lambda: isinstance(tui.screen, AskUserModal), "the question")
        tui.screen.dismiss("blue")
        await _until(pilot, lambda: _count(tui, "noted blue"), "the answer")
        await _until(pilot, tui.rt.agent_idle.is_set, "the end of the turn")
        tui._open_other(environment="local")
        tui._open_other(resume=first)
        await pilot.pause()
        blocks = _blocks(tui)
        tool = next(index for index, block in enumerate(blocks) if "ask_user" in block or "ToolBlock" in block)
        assert tool < next(index for index, block in enumerate(blocks) if "noted blue" in block)


@pytest.mark.anyio
async def test_events_that_arrive_while_the_app_closes_are_ignored(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        await tui.query_one("#transcript").remove()
        tui.post_message(TaskUsage("tokens", "detail"))
        tui.post_message(StreamRefresh())
        await pilot.pause()
    # run_test raises what a handler raised


@pytest.mark.anyio
async def test_resume_shows_a_running_session_with_its_text_and_queue(tui, model):
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service.session_id
        await _say(pilot, "earlier")
        await _until(pilot, lambda: _count(tui, "answer to earlier") and tui.rt.agent_idle.is_set())
        await _say(pilot, "slow one")
        await _until(pilot, lambda: _count(tui, "half of"))
        await _say(pilot, "queued one")
        await _say(pilot, "/new")
        assert tui.service.session_id != first
        assert not _count(tui, "half of")

        await _say(pilot, f"/resume {first}")

        assert tui.service.session_id == first
        for text in ("answer to earlier", "slow one", "half of", "queued one"):
            assert _count(tui, text) == 1, (text, _blocks(tui))
        assert [item["prompt"] for item in tui.service.queued_messages()] == ["queued one"]
        model.release.set()
        await _until(pilot, lambda: _count(tui, "answer to queued"), "the queued message")
        assert _count(tui, "half of the answer") == 1
        assert _count(tui, "half of") == 1


@pytest.mark.anyio
async def test_a_request_made_out_of_view_is_answered_after_going_back(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service
        await _say(pilot, "/new worktree")
        second = tui.service
        first.submit("ask me")
        await _until(pilot, lambda: first.interactions.has_pending(), "the request")
        await _say(pilot, "hello")
        await _until(pilot, lambda: _count(tui, "answer to hello") and tui.rt.agent_idle.is_set())
        assert not isinstance(tui.screen, AskUserModal)
        assert first.interactions.has_pending()

        await _say(pilot, f"/resume {first.session_id}")
        await _until(pilot, lambda: isinstance(tui.screen, AskUserModal), "the question")
        await pilot.press(*"blue", "enter")
        await _until(pilot, lambda: _count(tui, "noted blue"), "the answer")
        assert not first.interactions.has_pending() and not second.interactions.has_pending()
        assert not _count(tui, "answer to hello")


@pytest.mark.anyio
async def test_an_answer_goes_to_the_session_that_asked(tui, directory):
    """Even when another session comes into view while the question is open."""
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service
        second = directory.open(environment="worktree", interaction_broker=InteractionHub())
        await _say(pilot, "ask me")
        await _until(pilot, lambda: isinstance(tui.screen, AskUserModal), "the question")
        second.service.submit("ask me")
        await _until(pilot, second.interactions.has_pending, "the other request")
        tui._show(second)
        await pilot.press(*"blue", "enter")
        await _until(pilot, lambda: not first.interactions.has_pending(), "the first answer")
        assert second.interactions.has_pending()
        await _until(pilot, lambda: isinstance(tui.screen, AskUserModal), "the second question")
        await pilot.press(*"blue", "enter")
        await _until(pilot, lambda: _count(tui, "noted blue"), "the second answer")


@pytest.mark.anyio
async def test_what_another_session_still_had_to_draw_is_dropped(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        previous = tui.renderer
        late = SystemNotice("from the other session")
        late.source = previous
        await _say(pilot, "/new")
        tui.post_message(late)
        await pilot.pause()
        assert not _count(tui, "from the other session")


@pytest.mark.anyio
async def test_resuming_the_session_in_view_says_so_and_documents_stay_with_theirs(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service.session_id
        tui._documents.append("doc-1")
        await _say(pilot, f"/resume {first}")
        assert first in tui.renderer.notices[-1] and "you are in" in tui.renderer.notices[-1]
        await _say(pilot, "/new")
        assert tui._documents == []
        await _say(pilot, f"/resume {first}")
        assert tui._documents == ["doc-1"]


@pytest.mark.anyio
async def test_the_list_to_resume_leaves_out_the_session_in_view(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service.session_id
        await _say(pilot, "hello")
        await _until(pilot, lambda: _count(tui, "answer to hello") and tui.rt.agent_idle.is_set())
        await _say(pilot, "/resume")
        assert "No other saved sessions" in tui.renderer.notices[-1]
        await _say(pilot, "/new")
        await _say(pilot, "earlier")
        await _until(pilot, lambda: _count(tui, "answer to earlier") and tui.rt.agent_idle.is_set())
        await _say(pilot, "/resume")
        await _until(pilot, lambda: isinstance(tui.screen, ResumeModal), "the list")
        assert [item["session_id"] for item in tui.screen.sessions] == [first]
        await pilot.press("escape")


@pytest.mark.anyio
async def test_closing_returns_to_the_session_still_working(tui):
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service.session_id
        await _say(pilot, "slow one")
        await _until(pilot, lambda: _count(tui, "half of"))
        await _say(pilot, "/new")
        second = tui.service.session_id
        await _say(pilot, "/close")
        assert tui.service.session_id == first
        assert _count(tui, "half of") == 1
        assert _count(tui, f"Closed {second}") == 1


@pytest.mark.anyio
async def test_a_session_that_a_process_holds_without_answering_is_refused(tui, directory, monkeypatch):
    monkeypatch.setattr(directory_module, "_OWNER_SECONDS", 0.1)
    async with tui.run_test(size=(100, 40)) as pilot:
        first = tui.service.session_id
        await _say(pilot, "hello")
        await _until(pilot, lambda: _count(tui, "answer to hello") and tui.rt.agent_idle.is_set())
        await _say(pilot, "/new")
        shown = tui.service.session_id
        directory.close(first)
        held = project_session_links(directory.project_root).claim(first)
        await _say(pilot, f"/resume {first}")
        assert tui.service.session_id == shown
        assert "does not answer" in tui.renderer.notices[-1]
        held.release()


# --- both


def test_answers_to_approvals_are_not_redrawn_as_text(terminal):
    """The web view keeps a line for each answered approval; a terminal showed it when it was asked."""
    asked = {"id": "r", "kind": "approval", "phase": "approved", "decision": "allow", "interaction": {}}
    said = {"id": "t:assistant:0", "kind": "text", "role": "assistant", "text": "working"}
    service = terminal.opened.service
    turn = {"turn_id": "t", "segment": 0, "timeline": [said, asked], "tools": []}
    drawn = []
    fake = SimpleNamespace(
        runtime=service.runtime, publisher=service.publisher,
        rejoin=lambda attach: (view := {"history": [], "active_turn": turn, "queued": []}, attach(view))[0],
    )
    listener, view = rejoin_renderer(fake, SimpleNamespace(on_rejoin=lambda _session, view: drawn.append(view)))
    service.publisher.remove_listener(listener)
    assert [item["kind"] for item in view["active_turn"]["timeline"]] == ["text"]
    assert drawn == [view]


# --- the console


class Terminal:
    """Feeds lines to the console and collects what it asks and prints."""

    def __init__(self, directory) -> None:
        self.directory = directory
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.asked: list[str] = []
        self.renderer = ConsoleRenderer()
        self.output = io.StringIO()
        self.renderer._console = Console(file=self.output, width=200, highlight=False)
        self.hub = InteractionHub()
        self.opened = directory.open(environment="local", interaction_broker=self.hub)
        self.controller = CliInputController(
            service=self.opened.service, agent_idle=self.opened.runtime.agent_idle, renderer=self.renderer,
            prompter=self, hub=self.hub, directory=directory, read_main=self._read,
            resume_chooser=lambda recent: recent[-1]["session_id"],
            listener_id=attach_renderer(
                self.opened.publisher, self.renderer, session=self.opened.runtime.session_state,
            ),
        )

    def _read(self, _session, _queueing):
        try:
            return self.lines.get(timeout=0.02)
        except queue.Empty:
            return ""

    def collect_user(self, payload, _cancelled):
        self.asked.append(f"{self.controller.service.session_id}:{payload['question']}")
        return "blue"

    def wait(self, condition, message):
        deadline = time.monotonic() + 30
        while not condition():
            assert time.monotonic() < deadline, f"timed out waiting for {message}"
            time.sleep(0.01)


@pytest.fixture
def terminal(directory):
    return Terminal(directory)


def test_the_console_offers_only_other_sessions(terminal):
    offered = []
    terminal.controller._resume_chooser = lambda recent: offered.append(recent) or recent[0]["session_id"]
    terminal.controller.start()
    terminal.opened.service.persist()
    terminal.lines.put("/resume")
    terminal.wait(lambda: "No other saved sessions" in terminal.output.getvalue(), "the notice")
    assert offered == []
    terminal.lines.put("/exit")


def test_the_console_goes_back_to_a_running_session(terminal, model):
    first = terminal.opened
    terminal.controller.start()
    terminal.lines.put("slow one")
    terminal.wait(lambda: "half of " in terminal.renderer._content, "the answer's start")
    terminal.lines.put("queued one")
    terminal.lines.put("/new")
    terminal.wait(lambda: terminal.controller.service is not first.service, "the new session")
    terminal.wait(lambda: terminal.renderer._content == "", "a clear screen")
    terminal.lines.put(f"/resume {first.session_id}")
    terminal.wait(lambda: terminal.controller.service is first.service, "the first session")
    terminal.wait(lambda: "Queued: queued one" in terminal.output.getvalue(), "the queue")
    assert terminal.renderer._content == "half of "
    model.release.set()
    terminal.wait(lambda: "answer to queued" in terminal.output.getvalue(), "the queued message")
    assert "half of the answer" in terminal.output.getvalue()
    terminal.lines.put("/exit")


def test_the_console_asks_only_for_the_session_in_view(terminal):
    first = terminal.opened.service
    terminal.controller.start()
    terminal.lines.put("/new worktree")
    terminal.wait(lambda: terminal.controller.service is not first, "the new session")
    second = terminal.controller.service
    first.submit("ask me")
    terminal.wait(first.interactions.has_pending, "the first request")
    terminal.lines.put("ask me")
    terminal.wait(lambda: "noted blue" in terminal.output.getvalue(), "the second answer")
    assert terminal.asked == [f"{second.session_id}:Which color?"]
    assert first.interactions.has_pending()
    # Without an id, the chooser picks; here the oldest session, which is the first.
    terminal.lines.put("/resume")
    terminal.wait(lambda: not first.interactions.has_pending(), "the first answer")
    assert terminal.asked[1:] == [f"{first.session_id}:Which color?"]
    terminal.lines.put("/exit")


@pytest.mark.parametrize("leave", ["/exit", "/close"])
def test_the_console_ends_or_goes_back_after_switching(terminal, directory, monkeypatch, leave):
    first = terminal.opened
    repl = Repl(
        first.runtime, prompter=terminal, renderer=terminal.renderer, service=first.service, directory=directory,
    )
    monkeypatch.setattr("wright.interfaces.cli.repl.CliInputController", lambda **_kwargs: terminal.controller)
    main = threading.Thread(target=repl.run, daemon=True)
    main.start()
    terminal.lines.put("/new")
    terminal.wait(lambda: terminal.controller.service is not first.service, "the new session")
    terminal.lines.put(leave)
    if leave == "/close":
        terminal.wait(lambda: terminal.controller.service is first.service, "the first session")
        time.sleep(0.3)
        assert main.is_alive()
        terminal.lines.put("/close")
    main.join(8)
    assert not main.is_alive()


def test_the_console_goes_on_without_its_window_when_reading_from_it_fails_first(terminal, monkeypatch):
    first = terminal.opened
    controller = terminal.controller
    repl = Repl(first.runtime, prompter=terminal, renderer=terminal.renderer, service=first.service)
    monkeypatch.setattr("wright.interfaces.cli.repl.CliInputController", lambda **_kwargs: controller)
    # The reading thread died, and nobody has said yet that the window is gone; only the system knows.
    monkeypatch.setattr(controller, "start", controller.finished.set)
    monkeypatch.setattr(controller, "_home", type("Home", (), {"lost": True})())
    first.runtime.agent_idle.clear()

    main = threading.Thread(target=repl.run, daemon=True)
    main.start()
    main.join(8)

    assert not main.is_alive()  # it does not wait here for the work, which goes on
    assert repl.leaves_work and not first.service.closed
