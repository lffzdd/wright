import subprocess
from types import SimpleNamespace

import pytest

from wright.infrastructure.runtime import fonts


@pytest.mark.parametrize(("platform", "program"), [
    ("darwin", "/usr/bin/osascript"), ("linux", "fc-list"), ("win32", "powershell.exe"),
])
def test_the_families_are_named_once_in_order_without_the_systems_own(monkeypatch, platform, program):
    started = []

    def run(command, **_):
        started.append(command[0])
        return SimpleNamespace(stdout="Menlo\r\n.SF NS\n苹方\n@SimSun\narial\nMenlo\n\n".encode())

    monkeypatch.setattr(fonts.sys, "platform", platform)
    monkeypatch.setattr(fonts.subprocess, "run", run)
    assert fonts.installed_font_families() == ["arial", "Menlo", "苹方"]
    assert started == [program]


@pytest.mark.parametrize("problem", [FileNotFoundError("fc-list"), subprocess.TimeoutExpired("fc-list", 10)])
def test_a_computer_that_cannot_tell_has_no_list(monkeypatch, problem):
    def run(*_, **__):
        raise problem

    monkeypatch.setattr(fonts.subprocess, "run", run)
    assert fonts.installed_font_families() == []
