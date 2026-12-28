from __future__ import annotations

import json
from types import SimpleNamespace

from wright.interfaces.cli import background
from wright.interfaces.cli.background import run_background_command
from wright.interfaces.i18n import t


def test_another_computer_is_told_the_address_and_nothing_else(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(background, "supported", lambda: True)
    monkeypatch.setattr(background, "start", lambda root: asked.append(root) or SimpleNamespace(url="http://x/#k", version="1", pid=3))
    assert run_background_command(["start", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"url": "http://x/#k", "version": "1"}
    assert asked == [None]  # not the folder SSH happens to start in


def test_a_system_that_refuses_is_answered_with_the_command_that_allows_it(monkeypatch, capsys):
    monkeypatch.setattr(background, "supported", lambda: True)
    monkeypatch.setattr(background.sys, "platform", "linux")
    monkeypatch.setattr(background.getpass, "getuser", lambda: "me")
    monkeypatch.setattr(background, "set_boot_start", lambda on: False)
    assert run_background_command(["boot", "on"]) == 1
    assert "sudo loginctl enable-linger me" in capsys.readouterr().err
    monkeypatch.setattr(background, "set_boot_start", lambda on: True)
    assert run_background_command(["boot", "on"]) == 0
    assert capsys.readouterr().out.strip() == t("cli.background.boot_set")
