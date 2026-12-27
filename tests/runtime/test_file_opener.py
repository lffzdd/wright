import sys
from pathlib import Path

import pytest

from wright.domain.gateway.file_opener import FileOpenError
from wright.infrastructure.runtime import file_opener
from wright.infrastructure.runtime.file_opener import SystemFileOpener

FOLDER, FILE = Path("/work/shop"), Path("/work/shop/src/cart.js")


@pytest.fixture
def started(monkeypatch):
    """The commands that would have run; ``installed`` holds the editors on the PATH."""
    commands: list[list[str]] = []
    monkeypatch.setattr(SystemFileOpener, "_run", staticmethod(commands.append))
    monkeypatch.setattr(file_opener.Path, "is_file", lambda self: False)
    for name in ("VISUAL", "EDITOR"):
        monkeypatch.delenv(name, raising=False)
    return commands


def _installed(monkeypatch, *names):
    monkeypatch.setattr(file_opener.shutil, "which", lambda name: f"/bin/{name}" if name in names else None)


def _open(editor="auto", line: int | None = 12):
    SystemFileOpener().open_at(FILE, folder=FOLDER, line=line, editor=editor)


def test_the_first_installed_editor_opens_the_file_at_its_line(started, monkeypatch):
    _installed(monkeypatch, "cursor", "zed")
    _open()
    assert started == [["/bin/cursor", str(FOLDER), "--goto", f"{FILE}:12"]]


def test_the_persons_own_editor_comes_before_others(started, monkeypatch):
    _installed(monkeypatch, "code", "zed")
    monkeypatch.setenv("EDITOR", "zed --wait")
    _open(line=None)
    assert started == [["/bin/zed", str(FILE)]]


def test_the_chosen_editor_is_not_replaced_by_another(started, monkeypatch):
    _installed(monkeypatch, "code", "subl")
    _open("sublime")
    assert started == [["/bin/subl", f"{FILE}:12"]]
    _installed(monkeypatch, "code")
    with pytest.raises(FileOpenError, match="subl is not installed"):
        _open("sublime")


@pytest.mark.parametrize(("platform", "command"), [
    ("darwin", ["open", "-t", str(FILE)]), ("win32", ["notepad.exe", str(FILE)]),
])
def test_without_a_code_editor_a_text_program_opens_it_and_nothing_runs_it(started, monkeypatch, platform, command):
    _installed(monkeypatch, "xdg-open")
    monkeypatch.setattr(sys, "platform", platform)
    _open()
    assert started == [command]


def test_linux_without_a_code_editor_says_so(started, monkeypatch):
    _installed(monkeypatch, "xdg-open")
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(FileOpenError, match="code, cursor"):
        _open()
    assert started == []


def test_detect_editors_reports_installed_and_resolved(started, monkeypatch):
    _installed(monkeypatch, "cursor", "zed")
    monkeypatch.setenv("EDITOR", "zed --wait")
    opener = SystemFileOpener()
    auto = opener.detect_editors("auto")
    assert auto.installed == ("cursor", "zed")
    assert auto.auto == "zed"
    assert auto.resolved == "zed"

    chosen = opener.detect_editors("cursor")
    assert chosen.resolved == "cursor"
    assert chosen.auto == "zed"

    missing = opener.detect_editors("windsurf")
    assert missing.resolved is None
    assert missing.auto == "zed"
    assert opener.open_at(FILE, folder=FOLDER, line=None, editor="cursor") == "cursor"
