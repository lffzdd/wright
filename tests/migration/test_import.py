from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

from tests.migration.homes import claude_home, claude_row, codex_home, write_rows
from wright.application.composition.migration import migration
from wright.application.composition.settings import load_settings
from wright.application.composition.stores import project_checkpoints
from wright.application.migration.service import MigrationError
from wright.application.workspace.catalog import WorkspaceCatalog
from wright.application.workspace.timeline import project_timeline
from wright.core.paths import (
    user_agents_dir,
    user_instructions_path,
    user_skills_dir,
    wright_home,
)
from wright.infrastructure.storage.agent_definitions import parse_agent_markdown

# Rules that allow a command are for POSIX shells only.
COMMANDS = sys.platform != "win32"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home, project = tmp_path / "person", tmp_path / "shop"
    home.mkdir()
    project.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return project


def files(root: Path) -> dict[str, tuple[bytes, float]]:
    return {str(path): (path.read_bytes(), path.stat().st_mtime) for path in root.rglob("*") if path.is_file()}


def titles(found: dict, kind: str) -> list[str]:
    return [item["title"] for item in found["items"] if item["kind"] == kind]


def sessions(project: Path) -> list:
    store = project_checkpoints(project)
    return [store.load(row["session_id"]) for row in store.list_recent_sessions(50)]


def test_claude_code_is_shown_taken_over_and_left_as_it_was(project: Path) -> None:
    root = claude_home(Path.home(), project)
    before = files(Path.home())
    service = migration(project)
    assert service.tools() == [{"key": "claude", "name": "Claude Code"}]

    found = service.preview("claude")
    assert titles(found, "sessions") == ["Fix the cart total"]
    assert titles(found, "mcp") == ["docs", "shop-db"]
    assert sorted(titles(found, "skills")) == ["release", "tidy"]
    assert titles(found, "agents") == ["reviewer"]
    assert titles(found, "permissions") == [
        "Bash(git push:*)", "Read(./.env)", *(["Bash(git log:*)"] if COMMANDS else []), "WebFetch(domain:docs.python.org)",
    ]
    left = {item["what"]: item["reason"] for item in found["left_out"]}
    assert left == {"Bash(git * main)": "allow_rule", "Bash(no-such-tool:*)": "program_missing", "defaultMode": "own_choice", "model": "own_choice", "env": "environment",
                    "Old folder": "folder_missing", **({} if COMMANDS else {"Bash(git log:*)": "allow_rule"})}
    assert not [path for path in wright_home().glob("*.*") if not path.name.startswith("permission")], "looking takes nothing over"

    done = service.take("claude")
    assert done["failed"] == [] and len(done["imported"]) == len(found["items"])
    assert files(Path.home()) == before
    assert f"@{root / 'notes.md'}" in user_instructions_path().read_text()
    assert (user_skills_dir() / "release" / "template.md").is_file()
    assert "Tidy $ARGUMENTS." in (user_skills_dir() / "tidy" / "SKILL.md").read_text()
    agent = user_agents_dir() / "reviewer.md"
    assert parse_agent_markdown("reviewer", agent.read_text(), agent).tools == ("read", "grep")
    hooks = load_settings(None).hooks.config
    assert "npm run format" in Path(str(hooks)).read_text()
    assert [item["present"] for item in migration(project).preview("claude")["items"]] == [True] * len(found["items"])
    assert migration(project).take("claude") == {"imported": [], "failed": []}


def test_a_claude_code_conversation_goes_on_as_it_was_last_shown(project: Path) -> None:
    root = claude_home(Path.home(), project)
    wright_home().mkdir(parents=True, exist_ok=True)
    (wright_home() / "settings.json").write_text('{"llm": {"model": "some/model"}}')
    (wright_home() / "permission_settings.json").write_text('{"version": 2, "mode": "acceptEdits"}')
    migration(project).take("claude")
    [session] = sessions(project)
    assert (session.model_name, session.authorization.permission_mode) == ("some/model", "acceptEdits")
    items = project_timeline(session)
    assert [(item["kind"], item.get("text") or item.get("name") or item.get("tool")) for item in items] == [
        ("text", "Why is the total of the cart wrong?"), ("text", "I look at the code."), ("tool", "read"), ("shell", "shell"),
        ("text", "Decimals are added up."), ("text", "Fix it."), ("text", "Fixed: it adds up cents now."), ("imported", "Claude Code"),
    ]
    assert items[2]["arguments"] == {"file": "src/cart.js"} and items[2]["result"]["ok"]
    assert not items[3]["result"]["ok"]
    changed = (root / "projects" / "shop" / "one.jsonl").stat().st_mtime
    row = next(row for row in project_checkpoints(project).list_recent_sessions(50) if row["session_id"] == session.session_id)
    assert row["user_goal"] == "Fix the cart total"
    assert datetime.strptime(row["talked_at"], "%Y-%m-%d %H:%M:%S").timestamp() == pytest.approx(changed, abs=1)
    assert str(project) in {item["root"] for item in WorkspaceCatalog().list_projects()["projects"]}


def test_one_that_went_on_is_brought_up_to_date_unless_it_was_used_here(project: Path) -> None:
    root = claude_home(Path.home(), project)
    path = root / "projects" / "shop" / "one.jsonl"
    migration(project).take("claude")

    def goes_on(identity: str, parent: str, text: str, seconds: float) -> None:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows.append(claude_row("user", identity, parent, text, path.stat().st_mtime + seconds, cwd=str(project)))
        write_rows(path, rows, path.stat().st_mtime + seconds)

    goes_on("u4", "a5", "And the tax?", 60)
    assert [item["kind"] for item in migration(project).take("claude")["imported"]] == ["sessions"]
    [session] = sessions(project)
    assert "And the tax?" in [item.get("text") for item in project_timeline(session)]

    project_checkpoints(project).save(session)  # only opened and closed here
    goes_on("u5", "u4", "And shipping?", 60)
    assert [item["kind"] for item in migration(project).take("claude")["imported"]] == ["sessions"]

    [session] = sessions(project)
    session.append_user_message("Thanks.")
    project_checkpoints(project).save(session)  # used here
    goes_on("u6", "u5", "One more.", 60)
    assert migration(project).take("claude") == {"imported": [], "failed": []}


def test_codex_is_taken_over(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    codex_home(Path.home(), project)
    before = files(Path.home())
    service = migration(project)
    found = service.preview("codex")
    assert titles(found, "permissions") == [*(["git fetch origin"] if COMMANDS else []), "git push", "rm -r", "rm -rf"]
    assert titles(found, "sessions") == ["Add coupons"]
    assert {item["what"]: item["reason"] for item in found["left_out"]} == {
        "model": "own_choice", "sandbox_mode": "own_choice", "docs: enabled_tools, disabled_tools": "server_tools",
        **({} if COMMANDS else {"git fetch origin": "allow_rule"}),
    }
    assert service.take("codex")["failed"] == []
    assert files(Path.home()) == before
    servers = json.loads((wright_home() / "mcp.json").read_text())["mcpServers"]
    assert servers["tickets"]["headers"] == {"Authorization": "Bearer ${TICKETS_TOKEN}"} and servers["tickets"]["timeout"] == 30
    assert servers["docs"]["env"] == {"DOCS_HOME": "${DOCS_HOME}"}
    assert (user_skills_dir() / "weekly-report" / "SKILL.md").is_file() and (user_agents_dir() / "tester.md").is_file()

    [session] = sessions(project)
    items = project_timeline(session)
    assert [item.get("text") or item.get("name") or item["kind"] for item in items] == [
        "Add a coupon code.", "I add it.", "shell", "apply_patch", "status", "Go on.", "Done.", "imported",
    ]
    assert items[2]["arguments"] == {"command": "npm test"}


def test_what_wright_has_already_is_never_replaced(project: Path) -> None:
    claude_home(Path.home(), project)
    codex_home(Path.home(), project)
    user_instructions_path().parent.mkdir(parents=True, exist_ok=True)
    user_instructions_path().write_text("Mine.\n")
    (user_skills_dir() / "release").mkdir(parents=True)
    (user_skills_dir() / "release" / "SKILL.md").write_text("mine")
    migration(project).take("claude")
    migration(project).take("codex")
    text = user_instructions_path().read_text()
    assert text.startswith("Mine.\n\n# How I work") and text.endswith("Prefer small commits.\n")
    assert (user_skills_dir() / "release" / "SKILL.md").read_text() == "mine"
    assert "url" in json.loads((wright_home() / "mcp.json").read_text())["mcpServers"]["docs"], "the first of two stays"


def test_only_what_was_chosen_is_taken_and_one_failure_does_not_stop_the_rest(project: Path) -> None:
    root = claude_home(Path.home(), project)
    service = migration(project)
    chosen = [item["id"] for item in service.preview("claude")["items"] if item["kind"] in {"sessions", "mcp"}]
    os.chmod(root / "projects" / "shop" / "one.jsonl", 0o600)
    broken = service._tools["claude"]
    broken.conversation = lambda session: []  # type: ignore[method-assign]
    done = service.take("claude", chosen)
    assert [item["title"] for item in done["imported"]] == ["docs", "shop-db"]
    assert [item["title"] for item in done["failed"]] == ["Fix the cart total"]
    assert not user_instructions_path().exists()


def test_nothing_to_take_over(project: Path) -> None:
    assert migration(project).tools() == []
    with pytest.raises(MigrationError, match="nothing of Claude Code"):
        migration(project).preview("claude")


def test_unreadable_files_are_named(project: Path) -> None:
    root = Path.home() / ".claude"
    root.mkdir()
    (root / "settings.json").write_text("{")
    assert [(item["what"], item["reason"]) for item in migration(project).preview("claude")["left_out"]] == [("settings.json", "unreadable")]
