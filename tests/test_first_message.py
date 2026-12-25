"""``wright "TASK"``, ``--attach`` and text piped in: what a session starts with."""

import io
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from PIL import Image

from wright.application.session_runtime.errors import SessionServiceError
from wright.interfaces import first_message as module
from wright.interfaces.cli.args import parse_cli_args
from wright.interfaces.cli.input import CliInputController
from wright.interfaces.first_message import (
    PIPED_NAME,
    first_message,
    one_shot_message,
    piped_input,
)
from wright.interfaces.i18n import set_locale
from wright.interfaces.interaction import PROMPT_INTERRUPTED
from wright.interfaces.web.server import _session_to_show


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def parse(monkeypatch):
    set_locale("en")
    monkeypatch.setattr(sys, "stdin", Terminal())

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["wright", *argv])
        return parse_cli_args()

    return run


@pytest.fixture
def pipe(monkeypatch):
    """Standard input as a pipe; returns its other end."""
    read, write = os.pipe()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(fileno=lambda: read, isatty=lambda: False))
    ends = [write]

    def send(data):
        os.write(write, data)
        os.close(ends.pop())

    yield send
    for end in (*ends, read):
        os.close(end)


def test_a_task_starts_an_interface_or_is_the_prompt_of_a_single_run(parse, monkeypatch):
    for argv, expected in (
        (("fix it",), (None, "fix it")),
        (("--ui", "tui", "fix it", "--model", "a/b"), (None, "fix it")),
        (("-p", "fix it"), ("fix it", None)),
        (("-p", "--output", "json", "fix it"), ("fix it", None)),
        (("fix it", "-p"), ("fix it", None)),
        ((), (None, None)),
        (("  ",), (None, None)),
    ):
        args = parse(*argv)
        assert (args.prompt, args.task) == expected, argv
    monkeypatch.setattr(sys, "stdin", io.StringIO("from a pipe"))
    assert parse("-p").prompt == "-"


@pytest.mark.parametrize("argv, message", [
    (("-p", "one", "two"), 'Two prompts were given: "one" and "two"'),
    (("doctor",), "Did you mean --doctor?"),
    (("-p",), "-p needs a prompt"),
    (("--ui", "acp", "fix it"), "cannot be given with --ui acp"),
    (("--attach", "a.txt"), "--attach goes with a task"),
])
def test_what_cannot_be_meant_is_explained(parse, capsys, argv, message):
    with pytest.raises(SystemExit):
        parse(*argv)
    assert message in capsys.readouterr().err


def test_files_are_read_before_a_session_opens(parse, tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "shot.png")
    (tmp_path / "log.txt").write_text("boom")
    message = first_message(parse("--attach", str(tmp_path / "shot.png"), "--attach", str(tmp_path / "log.txt"), "why?"))
    assert message.text == "why?"
    assert [name for name, _data in message.images] == ["shot.png"]
    assert message.documents == (("log.txt", b"boom"),)
    assert first_message(parse()) is None
    (tmp_path / "bad.png").write_text("no image")
    for name in ("missing.txt", "bad.png"):
        with pytest.raises(SystemExit, match=f"Cannot attach .*{name}"):
            first_message(parse("--attach", str(tmp_path / name), "why?"))


def test_text_piped_in_goes_with_the_prompt(parse, pipe):
    pipe(b"diff --git a b")
    args = SimpleNamespace(prompt="review this", attach=[])
    assert one_shot_message(args).documents == ((PIPED_NAME, b"diff --git a b"),)


def test_an_empty_pipe_adds_nothing(pipe):
    pipe(b"\n")
    assert one_shot_message(SimpleNamespace(prompt="hi", attach=[])).documents == ()


def test_a_slow_pipe_is_read_to_its_end_and_a_silent_one_is_left(pipe, capsys):
    threading.Timer(0.2, pipe, [b"x" * 60_000]).start()
    assert len(piped_input()) == 60_000
    set_locale("en")
    read, write = os.pipe()
    try:
        sys.stdin.fileno = lambda: read
        started = time.monotonic()
        assert piped_input(0.1) == b""
        assert time.monotonic() - started < 2
        assert "Nothing arrived" in capsys.readouterr().err
    finally:
        os.close(write)


def test_a_silent_pipe_does_not_keep_the_program_from_ending():
    code = "from wright.interfaces.first_message import piped_input; piped_input(0.1)"
    process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert process.wait(30) == 0
    finally:
        process.kill()
        process.communicate()


class Service:
    session_id = "s"

    def __init__(self, refuse=False):
        self.sent, self.refuse = [], refuse

    def add_document(self, _session_id, name, _data):
        if self.refuse:
            raise SessionServiceError("too large")
        return {"id": f"doc-{name}"}

    def add_attachment(self, _session_id, name, _data):
        return {"id": f"image-{name}"}

    def submit(self, text, _command_id, **files):
        self.sent.append((text, files))


@pytest.fixture
def message():
    return module.FirstMessage("why?", (("shot.png", b"png"),), (("log.txt", b"boom"),))


def test_the_text_console_sends_the_task_first(message):
    service, shown = Service(), []
    renderer = SimpleNamespace(show_submitted_input=shown.append, on_system_notice=shown.append)
    controller = CliInputController(service=service, agent_idle=threading.Event(), renderer=renderer, first=message)
    controller._send(controller._take_first())
    assert shown == ["why? [Image #1]"]
    assert service.sent == [
        ("why? [Image #1]", {"document_ids": ["doc-log.txt"], "attachment_ids": ["image-shot.png"]})]


def test_a_task_that_cannot_be_sent_is_left_to_edit(message):
    notices = []
    controller = CliInputController(
        service=Service(refuse=True), agent_idle=threading.Event(), first=message,
        renderer=SimpleNamespace(on_system_notice=notices.append),
    )
    assert controller._take_first() is PROMPT_INTERRUPTED
    assert (controller._draft, notices) == ("why?", ["too large"])


def test_the_web_console_opens_the_session_that_was_asked_for(parse, message):
    opened, sent = [], []
    handle = SimpleNamespace(
        session_id="s1", submit=lambda *args: sent.append((args[0], *args[2:])),
        upload_attachment=lambda name, _data: {"id": f"image-{name}"},
        upload_document=lambda name, _data: {"id": f"doc-{name}"},
    )

    def create(**fields):
        opened.append((fields["resume"], fields["continue_latest"]))
        return handle

    manager = SimpleNamespace(create=create)
    assert _session_to_show(manager, parse(), None) == ""
    assert _session_to_show(manager, parse("--resume"), None) == ""
    assert opened == []
    assert _session_to_show(manager, parse("-c"), None) == "s1"
    assert _session_to_show(manager, parse("--resume", "old"), None) == "s1"
    assert sent == []
    assert _session_to_show(manager, parse("why?"), message) == "s1"
    assert opened == [(None, True), ("old", False), (None, False)]
    assert sent == [("why?", ["image-shot.png"], ["doc-log.txt"], [])]
