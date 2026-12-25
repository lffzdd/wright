"""Earlier messages and the person's own editor, in both terminal interfaces."""

import json
import sys
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

import wright.infrastructure.persistence.prompt_history as history_module
import wright.interfaces.tui.app as tui_app
from wright.application.composition.terminal_input import prompt_history
from wright.domain.gateway.prompt_history import PastPrompt
from wright.domain.gateway.runtime_types import EditorUnavailable
from wright.domain.model.session import Session
from wright.infrastructure.persistence.prompt_history import PromptHistoryFile
from wright.infrastructure.runtime import editor
from wright.interfaces.cli.main_prompt import main_prompt
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.history_search import HistorySearchModal, matching
from wright.interfaces.tui.renderer import TUIRenderer


@pytest.fixture
def history(tmp_path):
    return PromptHistoryFile(tmp_path / "state" / "prompt_history.jsonl")


def _texts(history):
    return [prompt.text for prompt in history.entries()]


def _use_editor(monkeypatch, tmp_path, code):
    """An editor that is a Python program with the file in ``path``."""
    script = tmp_path / "my editor.py"
    script.write_text(f"import pathlib, sys\npath = pathlib.Path(sys.argv[-1])\n{code}\n")
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.setenv("EDITOR", f'"{sys.executable}" "{script}"')


def test_history_keeps_each_text_once_where_it_was_sent_last(history):
    for text in ("one", "two\nlines", "one", "  ", "é 😀"):
        history.add(text)
    assert _texts(PromptHistoryFile(history.path)) == ["two\nlines", "one", "é 😀"]
    assert history.entries()[0].sent_at


def test_history_survives_a_damaged_line_and_a_cut_one(history):
    history.add("before")
    with history.path.open("a") as handle:
        handle.write('[1]\nnot json\n{"text": 5}\n{"text": "cut')
    history.add("after")
    assert _texts(history) == ["before", "after"]


def test_history_is_private_and_does_not_grow_without_end(history, monkeypatch):
    monkeypatch.setattr(history_module, "_KEPT", 3)
    monkeypatch.setattr(history_module, "_TRIMMED_AT", 6)
    for index in range(8):
        history.add(str(index))
    assert _texts(history) == ["3", "4", "5", "6", "7"]
    if sys.platform != "win32":
        assert history.path.stat().st_mode & 0o077 == 0


def test_history_written_by_several_threads_stays_readable(history):
    threads = [threading.Thread(target=lambda n=n: [history.add(f"{n}-{i}") for i in range(20)]) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(_texts(history)) == 80
    assert all(json.loads(line) for line in history.path.read_text().splitlines())


def test_a_history_that_cannot_be_written_does_not_stop_the_message(tmp_path):
    (tmp_path / "file").write_text("")
    PromptHistoryFile(tmp_path / "file" / "history.jsonl").add("text")


def test_search_needs_every_word_and_shows_the_newest_first():
    prompts = [PastPrompt("Fix the login test"), PastPrompt("fix docs"), PastPrompt("test LOGIN again")]
    assert [prompt.text for prompt in matching(prompts, "login TEST")] == ["test LOGIN again", "Fix the login test"]
    assert len(matching(prompts, "")) == 3


def test_editor_returns_what_was_saved(monkeypatch, tmp_path):
    _use_editor(monkeypatch, tmp_path, "path.write_text(path.read_text(encoding='utf-8').strip() + ' wörld\\n', encoding='utf-8')")
    assert editor.edit_text("héllo") == "héllo wörld"


@pytest.mark.parametrize("code", ["path.write_text('lost'); sys.exit(1)", "path.unlink()"])
def test_editor_that_gives_up_leaves_the_message(monkeypatch, tmp_path, code):
    _use_editor(monkeypatch, tmp_path, code)
    assert editor.edit_text("draft") is None


def test_editor_that_does_not_exist_is_named(monkeypatch):
    monkeypatch.setenv("VISUAL", "no-such-editor --flag")
    with pytest.raises(EditorUnavailable, match="no-such-editor"):
        editor.edit_text("draft")


@pytest.mark.parametrize(("chosen", "arguments"), [
    ("code", ["--wait"]), ("code -w", ["-w"]), ("subl --wait -n", ["--wait", "-n"]), ("vim -u NONE", ["-u", "NONE"]),
])
def test_editors_with_their_own_window_are_waited_for(chosen, arguments):
    assert editor._editor_command({"EDITOR": chosen})[1:] == arguments


def test_editor_does_not_get_wrights_keys(monkeypatch, tmp_path):
    from wright.core.paths import wright_home

    wright_home().mkdir(parents=True, exist_ok=True)
    (wright_home() / ".env").write_text("OPENAI_API_KEY=sk-from-file\n")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-from-file")
    _use_editor(monkeypatch, tmp_path, "import os; path.write_text(os.environ.get('OPENAI_API_KEY', 'none'))")
    assert editor.edit_text("") == "none"


def _type(history, keys):
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        session = main_prompt(history)

        def send_once_drawn(_app):
            # Drawing is what starts loading the history; keys sent before may find it empty.
            session.app.after_render -= send_once_drawn
            typed.send_text(keys)

        session.app.after_render += send_once_drawn
        return session.prompt("> ")


def test_cli_recalls_and_searches_what_an_earlier_session_sent(history):
    assert _type(history, "fix the login test\r") == "fix the login test"
    assert _type(history, "write docs\r") == "write docs"
    assert _type(history, "\x1b[A\r") == "write docs"
    assert _type(history, "\x12login\r\r") == "fix the login test"
    _type(history, "/exit\r")
    assert _texts(history) == ["write docs", "fix the login test"]


def test_cli_edits_the_line_in_the_editor(history, monkeypatch, tmp_path):
    _use_editor(monkeypatch, tmp_path, "path.write_text(path.read_text() + 'second line')")
    with create_pipe_input() as typed, create_app_session(input=typed, output=DummyOutput()):
        session = main_prompt(history)

        def send_once_edited(buffer):
            if "second" in buffer.text:
                typed.send_text("\r")

        session.default_buffer.on_text_changed += send_once_edited
        typed.send_text("first\x07")
        assert session.prompt("> ") == "first\nsecond line"


class _App(WrightTUI):
    def _refresh_status(self) -> None:
        pass


@pytest.fixture
def app(tmp_path):
    session = Session.create("root", tmp_path)
    service = SimpleNamespace(
        start=lambda: None, close=lambda **_kw: None, history=list, skills=list, submit=lambda *_args, **_kw: None,
        runner=SimpleNamespace(thread=None),
    )
    return _App(SimpleNamespace(renderer=TUIRenderer(), session_state=session, resumed=False), service=service)


@pytest.mark.anyio
async def test_tui_finds_an_earlier_message_of_the_project(app, tmp_path):
    past = prompt_history(tmp_path)
    for text in ("fix the login test\nand its docs", "write docs", "rename the module"):
        past.add(text)
    async with app.run_test(size=(80, 24)) as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press("d", "ctrl+r", *"docs", "ctrl+r")
        await pilot.pause()
        assert isinstance(app.screen, HistorySearchModal)
        assert "and its docs" in str(app.screen.query_one("#history-preview").render())
        await pilot.press("enter")
        await pilot.pause()
        assert composer.text == "fix the login test\nand its docs"
        assert app.focused is composer

        await pilot.press("ctrl+r", *"nothing like this", "enter")
        assert isinstance(app.screen, HistorySearchModal)
        await pilot.press("escape")
        await pilot.pause()
        assert composer.text == "fix the login test\nand its docs"


@pytest.mark.anyio
async def test_tui_recalls_messages_of_other_sessions_and_keeps_new_ones(app, tmp_path):
    prompt_history(tmp_path).add("from yesterday")
    async with app.run_test(size=(80, 24)) as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press("up")
        assert composer.text == "from yesterday"
        await pilot.press("down", *"new", "enter")
        await pilot.pause()
    assert [prompt.text for prompt in prompt_history(tmp_path).entries()] == ["from yesterday", "new"]


@pytest.mark.anyio
async def test_tui_edits_the_message_in_the_editor(app, monkeypatch):
    given = []
    monkeypatch.setattr(tui_app, "edit_text", lambda text: given.append(text) or "from the editor")
    monkeypatch.setattr(app, "suspend", nullcontext)
    async with app.run_test(size=(80, 24)) as pilot:
        composer = app.query_one(MultilineComposer)
        await pilot.press(*"hi", "ctrl+g")
        assert (given, composer.text) == (["hi"], "from the editor")

        def missing(_text):
            raise EditorUnavailable("nope")

        monkeypatch.setattr(tui_app, "edit_text", missing)
        await pilot.press("ctrl+g")
        assert composer.text == "from the editor"
        assert ["nope" in notice.message for notice in app._notifications] == [True]
