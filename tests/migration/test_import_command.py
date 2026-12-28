from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.migration.homes import claude_home, codex_home
from wright.core.paths import user_instructions_path, wright_home
from wright.interfaces.cli.import_command import run_import_command


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home, project = tmp_path / "person", tmp_path / "shop"
    home.mkdir()
    project.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.chdir(project)
    return home


def test_without_another_tool(capsys) -> None:
    assert run_import_command([]) == 1
    assert "Neither Claude Code nor Codex" in capsys.readouterr().out


def test_it_shows_first_and_takes_over_only_when_told(home: Path, capsys, monkeypatch) -> None:
    claude_home(home, Path.cwd())
    codex_home(home, Path.cwd())
    assert run_import_command(["--dry-run"]) == 0
    shown = capsys.readouterr().out
    assert "From Claude Code:" in shown and "From Codex:" in shown and "Fix the cart total" in shown
    assert "Bash(git * main): no rule in Wright allows exactly this" in shown
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert run_import_command(["claude"]) == 1
    assert "--yes" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _question: "n")
    assert run_import_command(["claude"]) == 0
    assert not user_instructions_path().exists() and not (wright_home() / "mcp.json").exists()


def test_one_kind_as_json(home: Path, capsys) -> None:
    claude_home(home, Path.cwd())
    assert run_import_command(["claude", "--only", "mcp", "--yes", "--json"]) == 0
    assert [item["title"] for item in json.loads(capsys.readouterr().out)["imported"]] == ["docs", "shop-db"]
    assert not user_instructions_path().exists()
