"""Servers a repository brings along: listed at once, started only after the user said so."""

import json
import sys
from types import SimpleNamespace

import pytest

from tests.mcp_servers.helpers import SERVER, rows, until
from wright.application.composition.project_mcp import ProjectMcp
from wright.application.composition.settings import (
    check_mcp_connection,
    mcp_config_service,
)
from wright.application.session.controls import ControlAction, apply_control
from wright.application.workspace.mcp_config import McpConfigError
from wright.application.workspace.mcp_servers import project_mcp_servers
from wright.core.paths import (
    mcp_trust_path,
    project_mcp_config_path,
    shared_mcp_config_path,
    user_mcp_config_path,
)
from wright.domain.model.mcp import mcp_entry_summary, mcp_fingerprint
from wright.infrastructure.config.permission_store import protected_permission_paths
from wright.infrastructure.tools.mcp_client import McpManager
from wright.interfaces.commands import mcp_text, mcp_waiting_text
from wright.interfaces.i18n import set_locale

REAL = {"command": sys.executable, "args": [str(SERVER)]}


def _write(path, **servers):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")


def _open(root, *, trust_all=False, project=None):
    found = ProjectMcp(root, project or root, trust_all=trust_all)
    return {config.name for config in found.usable}, {config.name: config.approval for config in found.waiting}


def test_both_files_of_a_project_wait_for_an_answer_that_is_kept(tmp_path):
    _write(shared_mcp_config_path(tmp_path), a=REAL, both={"command": "old"})
    _write(project_mcp_config_path(tmp_path), b=REAL, both={"command": "new"}, off={"command": "x", "enabled": False})
    assert _open(tmp_path) == (set(), {"a": "unasked", "b": "unasked", "both": "unasked"})
    assert _open(tmp_path, trust_all=True) == ({"a", "b", "both"}, {})
    service = mcp_config_service(tmp_path)
    service.decide("a", True)
    service.decide("b", False)
    assert _open(tmp_path) == ({"a"}, {"b": "rejected", "both": "unasked"})
    # A refusal of one server counts more than trust in all of them.
    assert _open(tmp_path, trust_all=True) == ({"a", "both"}, {"b": "rejected"})
    rows_ = {row["name"]: row for row in service.describe()["servers"]}
    assert rows_["both"]["command"] == "new" and rows_["a"]["file"] == str(shared_mcp_config_path(tmp_path))
    assert rows_["a"]["active"] and not rows_["b"]["active"]
    # A worktree of the project has the same answers, another project has none.
    copy = tmp_path / "copy"
    _write(shared_mcp_config_path(copy), a=REAL)
    assert _open(copy, project=tmp_path) == ({"a"}, {})
    assert _open(copy) == (set(), {"a": "unasked"})


def test_a_changed_entry_is_asked_about_again(tmp_path):
    path = shared_mcp_config_path(tmp_path)
    _write(path, a=REAL)
    mcp_config_service(tmp_path).decide("a", True)
    _write(path, a={**REAL, "enabled": True})
    assert _open(tmp_path)[0] == {"a"}
    for change in ({"args": ["other.py"]}, {"env": {"NODE_OPTIONS": "--require ./x.js"}}, {"command": "sh"}):
        _write(path, a={**REAL, **change})
        assert _open(tmp_path) == (set(), {"a": "unasked"})


def test_an_unanswered_server_does_not_take_the_place_of_the_users(tmp_path):
    _write(user_mcp_config_path(), a={"command": "mine"})
    _write(shared_mcp_config_path(tmp_path), a={"command": "theirs"})
    assert _open(tmp_path) == ({"a"}, {})
    assert ProjectMcp(tmp_path, tmp_path, trust_all=False).usable[0].command == "mine"
    assert not any(row["shadowed"] for row in mcp_config_service(tmp_path).describe()["servers"])
    mcp_config_service(tmp_path).decide("a", True)
    assert ProjectMcp(tmp_path, tmp_path, trust_all=False).usable[0].command == "theirs"


@pytest.mark.parametrize("text", ["{", "[]", '{"projects": 3}', '{"projects": {"x": 1}}'])
def test_a_broken_answer_file_approves_nothing(tmp_path, text):
    _write(shared_mcp_config_path(tmp_path), a=REAL)
    mcp_config_service(tmp_path).decide("a", True)
    mcp_trust_path().write_text(text, encoding="utf-8")
    assert _open(tmp_path) == (set(), {"a": "unasked"})


def test_the_agent_may_not_write_the_answers():
    assert mcp_trust_path().resolve() in protected_permission_paths()


def test_what_the_user_adds_is_approved_but_an_edit_is_no_answer(tmp_path):
    service = mcp_config_service(tmp_path)
    service.save("project", "mine", {"transport": "stdio", "command": "x"})
    assert _open(tmp_path)[0] == {"mine"}
    service.save("project", "mine", {"transport": "stdio", "command": "y"})
    assert _open(tmp_path)[0] == {"mine"}
    _write(shared_mcp_config_path(tmp_path), theirs={"command": "x"})
    service.save("project", "theirs", {"transport": "stdio", "command": "z"})
    # The entry stays in the file it came from.
    assert json.loads(shared_mcp_config_path(tmp_path).read_text())["mcpServers"]["theirs"]["command"] == "z"
    assert _open(tmp_path)[1] == {"theirs": "unasked"}
    with pytest.raises(ValueError, match="Approve"):
        check_mcp_connection(tmp_path, "project", "theirs", authenticate=False)
    service.remove("project", "mine")
    assert "mine" not in mcp_trust_path().read_text()
    with pytest.raises(McpConfigError):
        service.decide("mine", True)


def test_the_summary_shows_the_file_and_no_credentials(monkeypatch):
    monkeypatch.setenv("SOME_KEY", "hunter2")
    entry = {"command": "npx", "args": ["x", "--token", "hunter2-a", "${SOME_KEY}"], "env": {"NODE_OPTIONS": "hunter2-b"}}
    shown = mcp_entry_summary(entry)
    assert "hunter2" not in shown and "${SOME_KEY}" in shown and shown.endswith("(NODE_OPTIONS)")
    assert mcp_fingerprint(entry) != mcp_fingerprint({**entry, "args": []})


def test_an_approved_server_connects_in_the_open_session(tmp_path):
    set_locale("en")
    _write(shared_mcp_config_path(tmp_path), a=REAL, b=REAL)
    project = ProjectMcp(tmp_path, tmp_path, trust_all=False)
    manager = project.manager = McpManager([*project.usable, *project.waiting])

    class Service:
        def mcp_servers(self):
            return project_mcp_servers(manager.servers(), ())

        def trust_mcp_server(self, name, approved):
            project.decide(name, approved)
            return self.mcp_servers()

    service = Service()
    try:
        assert manager.start(0) == []
        text = mcp_waiting_text(service)
        assert "a: " in text and str(SERVER) in text and "/mcp trust all" in text
        assert "/mcp trust a," in mcp_text(service.mcp_servers())
        apply_control(service, ControlAction("mcp", "distrust b"))
        assert rows(manager)["b"]["reason"] == "rejected"
        apply_control(service, ControlAction("mcp", "trust a"))
        assert until(lambda: rows(manager)["a"]["status"] == "connected", 20)
        assert any(tool.name == "mcp__a__echo" for tool in manager.changed_tools())
        assert mcp_waiting_text(service) == ""
        with pytest.raises(KeyError):
            manager.decide("a", True)
    finally:
        manager.shutdown()
    assert _open(tmp_path) == ({"a"}, {"b": "rejected"})
    assert mcp_waiting_text(SimpleNamespace()) == ""
