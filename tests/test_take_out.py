"""``/copy`` and ``/export`` in both terminals."""

import base64
import os
import sys
from types import SimpleNamespace

import pytest

from wright.application.session.controls import interpret_control
from wright.domain.model.session import Session
from wright.infrastructure.runtime import clipboard
from wright.interfaces import take_out as module
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.take_out import (
    conversation_markdown,
    take_out,
    terminal_clipboard,
)
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.renderer import TUIRenderer

_commands = clipboard._commands  # before the fixture that protects the real clipboard

HISTORY = [
    {"turn_id": "t1", "run_id": "r1", "status": "completed", "user": "Fix 登录", "assistant": "First.",
     "attachments": [{"filename": "a.png"}], "tools": [{"name": "shell"}]},
    {"turn_id": "t1", "run_id": "r1", "status": "completed", "user": "Fix 登录", "assistant": "Still the first."},
    {"turn_id": "own_1", "run_id": "", "status": "completed", "user": "!git status", "assistant": ""},
    {"turn_id": "t2", "run_id": "r2", "status": "failed", "user": "Go on", "assistant": "Connection lost"},
    {"turn_id": "t3", "run_id": "r3", "status": "completed", "user": "Again", "assistant": "```py\nx\n```"},
]
CONVERSATION = """# Fix the login

## You

Fix 登录

a.png

## Wright

First.

## Wright

Still the first.

## You

Go on

## Wright

Connection lost

## You

Again

## Wright

```py
x
```
"""


@pytest.fixture
def session(tmp_path):
    session = Session.create("root", tmp_path)
    session.session_label = "Fix the login"
    return session


@pytest.fixture
def run(session):
    def run(line, history=HISTORY):
        sent = []
        text = take_out(SimpleNamespace(history=lambda: history), session, interpret_control(line), sent.append)
        return text, sent

    return run


def test_copy_takes_an_answer_or_everything(run):
    assert run("/copy")[1] == ["```py\nx\n```"]
    assert run("/copy 2")[1] == ["Still the first."]  # an error is not an answer
    assert run("/copy all")[1] == [CONVERSATION]
    assert "only 3 answers" in run("/copy 4")[0]
    for wrong in ("0", "-1", "last"):
        text, sent = run(f"/copy {wrong}")
        assert "/copy all" in text and not sent
    for line in ("/copy", "/copy all", "/export"):
        assert run(line, []) == ("There is nothing to take along yet.", [])


def test_it_says_where_the_text_went(run, monkeypatch):
    assert "terminal" in run("/copy")[0]
    monkeypatch.setattr(module, "copy_text", lambda _text: True)
    assert run("/copy") == ("Copied (11 characters).", [])


def test_export_writes_a_file_and_replaces_none(run, tmp_path):
    assert run("/export")[0] == f"Saved to {tmp_path / 'Fix the login.md'}"
    assert (tmp_path / "Fix the login.md").read_text(encoding="utf-8") == CONVERSATION
    assert run("/export .")[0].endswith("Fix the login 2.md")
    assert run('/export "my notes"')[0].endswith("my notes.md")
    assert run(f"/export {tmp_path / 'talk.txt'}")[0].endswith("talk.txt")
    with pytest.raises(ValueError, match="already exists"):
        run("/export talk.txt")
    with pytest.raises(ValueError, match="no folder"):
        run("/export gone/talk.md")


def test_any_title_makes_a_file_name(session, run):
    session.session_label = 'a/b: "c"\n' + "x" * 200
    name = run("/export")[0].rsplit(os.sep, 1)[-1]
    assert name.startswith("a b c x") and len(name) < 70
    session.session_label = "..."
    assert run("/export")[0].endswith("conversation.md")
    assert conversation_markdown("", HISTORY).startswith("# Wright\n")


def test_the_terminal_is_asked_in_its_own_words(monkeypatch, capsys):
    monkeypatch.setattr(sys, "__stdout__", sys.stdout)
    terminal_clipboard("登录")
    assert capsys.readouterr().out == f"\x1b]52;c;{base64.b64encode('登录'.encode()).decode()}\a"


@pytest.mark.skipif(os.name == "nt", reason="uses shell scripts as programs")
def test_the_first_program_that_works_gets_the_text(tmp_path, monkeypatch):
    for name, code in (("xclip", "exit 1"), ("xsel", f'cat > "{tmp_path}/copied"')):
        (tmp_path / name).write_text(f"#!/bin/sh\n{code}\n")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(clipboard, "_commands", lambda environment: clipboard._of_the_desktop({"DISPLAY": ":0"}))
    assert clipboard.copy_text("登录\n")
    assert (tmp_path / "copied").read_text(encoding="utf-8") == "登录\n"


def test_which_clipboard_is_in_front_of_the_person(monkeypatch):
    def programs(platform, name="posix", **environment):
        monkeypatch.setattr(clipboard.sys, "platform", platform)
        monkeypatch.setattr(clipboard, "os", SimpleNamespace(name=name))
        return [command[0] for command in _commands(environment)]

    assert programs("darwin") == ["pbcopy"]
    assert programs("darwin", SSH_TTY="/dev/ttys1") == []
    assert programs("win32", "nt") == ["powershell.exe"]
    assert programs("linux") == []
    assert programs("linux", WAYLAND_DISPLAY="w", DISPLAY=":0") == ["wl-copy", "xclip", "xsel"]
    assert programs("linux", WSL_DISTRO_NAME="Ubuntu") == ["powershell.exe"]


@pytest.mark.anyio
async def test_the_tui_takes_both_commands(session, tmp_path, monkeypatch):
    service = SimpleNamespace(
        start=lambda: None, close=lambda **_kw: None, history=lambda: HISTORY, skills=list, runner=SimpleNamespace(thread=None),
    )
    app = WrightTUI(SimpleNamespace(renderer=TUIRenderer(), session_state=session, resumed=False), service=service)
    notices = []
    async with app.run_test(size=(80, 24)) as pilot:
        monkeypatch.setattr(app.renderer, "on_system_notice", notices.append)
        composer = app.query_one(MultilineComposer)
        for line in ("/copy", "/export talk", "/export talk"):
            composer.set_text(line)
            await pilot.press("enter")
            await pilot.pause()
        assert app.clipboard == "```py\nx\n```"
    assert "terminal" in notices[0] and "Saved to" in notices[1] and "already exists" in notices[2]
    assert (tmp_path / "talk.md").is_file()


def test_the_plain_terminal_takes_both_commands(session, tmp_path, monkeypatch):
    notices = []
    controller = object.__new__(CliInputController)
    controller._renderer = SimpleNamespace(on_system_notice=notices.append)
    controller._service = SimpleNamespace(
        history=lambda: HISTORY, runtime=SimpleNamespace(session_state=session), skills=list, mcp_servers=list)
    monkeypatch.setattr(module, "copy_text", lambda _text: True)
    for line in ("/copy 3", "/export talk", "/export talk"):
        assert controller._dispatch_control(line)
    assert "Copied" in notices[0] and "Saved to" in notices[1] and "already exists" in notices[2]
