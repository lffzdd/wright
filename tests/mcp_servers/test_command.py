"""``wright mcp``: servers are added the way their instructions say, and checked at once."""

import io
import json
import sys

import pytest

from tests.mcp_servers.helpers import SERVER
from wright.application.composition import doctor
from wright.core.paths import project_mcp_config_path, user_mcp_config_path
from wright.infrastructure.tools.mcp_client import load_mcp_config
from wright.interfaces.cli import mcp
from wright.interfaces.i18n import set_locale


@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    set_locale("en")
    monkeypatch.chdir(tmp_path)
    # Reads the developer's own .env.
    monkeypatch.setattr(mcp, "load_env", lambda: None)

    def run(*words):
        code = mcp.run_mcp_command(list(words))
        out, err = capsys.readouterr()
        return code, out, err

    return run


def servers(path=None):
    return json.loads((path or user_mcp_config_path()).read_text())["mcpServers"]


@pytest.mark.parametrize("words, entry", [
    ("s npx @playwright/mcp@latest", {"type": "stdio", "command": "npx", "args": ["@playwright/mcp@latest"]}),
    ("s npx -y some-server -e x", {"type": "stdio", "command": "npx", "args": ["-y", "some-server", "-e", "x"]}),
    ("--env KEY=a=b s -- npx -y x", {"type": "stdio", "command": "npx", "args": ["-y", "x"], "env": {"KEY": "a=b"}}),
    ("s --env KEY=v -- npx x", {"type": "stdio", "command": "npx", "args": ["x"], "env": {"KEY": "v"}}),
    ("--transport stdio s --env K=v npx x", {"type": "stdio", "command": "npx", "args": ["x"], "env": {"K": "v"}}),
    ("--transport http s https://x.test/mcp", {"type": "http", "url": "https://x.test/mcp"}),
    ("s https://x.test/mcp -t http --timeout 5", {"type": "http", "url": "https://x.test/mcp", "timeout": 5.0}),
    ("s https://x.test/sse", {"type": "sse", "url": "https://x.test/sse"}),
    ("s --url https://x.test --bearer-token-env-var TOKEN",
     {"type": "http", "url": "https://x.test", "headers": {"Authorization": "Bearer ${TOKEN}"}}),
])
def test_the_lines_from_server_instructions_work(command, words, entry):
    code, out, err = command("add", "--no-check", *words.split())
    assert (code, err) == (0, "") and "Added s to" in out
    assert servers() == {"s": entry}


def test_a_header_is_split_at_its_first_colon(command):
    command("add", "--no-check", "-H", "Authorization: Bearer a:b", "s", "https://x.test")
    assert servers()["s"]["headers"] == {"Authorization": "Bearer a:b"}


@pytest.mark.parametrize("words, message", [
    ("add s", "Give a name and either an address or a program"),
    ("add s https://x.test https://y.test", "Give a name and either"),
    ("add --env A s npx", "--env must look like KEY=VALUE"),
    ("add --env A=1 s https://x.test", "Use --header for a remote server"),
    ("add --header A:1 s npx", "need an address"),
    ("add -t stdio s https://x.test", "needs --transport http or sse"),
    ("add bad/name npx", "Name may use letters"),
    ("add --timeout -1 s npx", "timeout: must be"),
    ("add-json s {", "not valid JSON"),
    ("add-json {}", "Give the server a name"),
    ("remove s", "No MCP server named s"),
])
def test_a_mistake_is_explained_and_changes_nothing(command, words, message):
    code, _out, err = command(*words.split())
    assert code == 1 and message in err
    assert not user_mcp_config_path().exists()


def test_json_from_server_instructions_is_taken_as_it_is(command, monkeypatch):
    block = {"mcpServers": {"a": {"command": "npx", "args": ["-y", "a"]}, "b": {"url": "https://x.test", "startup_timeout": 9}}}
    assert command("add-json", "--no-check", json.dumps(block))[0] == 0
    assert servers()["a"] == {"type": "stdio", "command": "npx", "args": ["-y", "a"]}
    assert servers()["b"] == {"type": "http", "url": "https://x.test", "startup_timeout": 9}
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"command": "npx"}'))
    assert command("add-json", "--no-check", "c", "-")[0] == 0
    assert servers()["c"] == {"type": "stdio", "command": "npx"}
    code, _out, err = command("add-json", "a", '{"command": "other"}')
    assert code == 1 and "already set up" in err


def test_a_server_is_tried_when_it_is_added(command):
    code, out, _err = command("add", "good", "--", sys.executable, str(SERVER))
    assert code == 0 and "good: connected, " in out
    # It stays set up; the person may only have to start something.
    code, out, _err = command("add", "bad", "no-such-program-here")
    assert code == 0 and "bad: not connected" in out and "no-such-program-here" in out
    code, out, _err = command("check")
    assert code == 1 and "good: connected" in out and "bad: not connected" in out
    command("disable", "bad")
    assert command("check")[0] == 0
    assert "bad  (every project, off)" in command("list")[1]
    command("enable", "bad")
    command("remove", "bad")
    assert set(servers()) == {"good"}


def test_a_repositorys_servers_are_shown_before_they_are_approved(command, tmp_path):
    assert command("trust")[1].startswith("No server")
    (tmp_path / ".mcp.json").write_text(json.dumps({"mcpServers": {"a": {"command": "npx", "args": ["a"]}, "b": {"url": "https://b.test"}}}))
    code, out, _err = command("trust")
    assert code == 1 and "a  npx a" in out and "b  https://b.test" in out
    assert "waiting for approval" in command("list")[1]
    assert "Approved a: npx a" in command("trust", "a")[1]
    assert command("distrust", "b")[0] == 0
    assert "refused" in command("list")[1]
    assert command("trust", "--all")[1].startswith("No server")
    assert command("trust", "nope")[0] == 1


def test_a_project_server_the_user_adds_is_approved(command, tmp_path):
    assert command("add", "--no-check", "-s", "project", "s", "npx", "x")[0] == 0
    assert "waiting" not in command("list")[1]
    assert set(servers(project_mcp_config_path(tmp_path))) == {"s"}
    command("add", "--no-check", "s", "npx", "y")
    code, _out, err = command("remove", "s")
    assert code == 1 and "set up twice" in err
    assert command("remove", "s", "--scope", "project")[0] == 0
    assert set(servers()) == {"s"}


def test_a_list_hides_credentials(command):
    command("add", "--no-check", "--env", "API_KEY=secret-1", "s", "npx", "--token", "secret-2")
    for words in (("list",), ("list", "--json")):
        out = command(*words)[1]
        assert "npx" in out and "secret" not in out


def test_variables_come_from_the_environment(command, monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_TEST_TOKEN", "abc")
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {
        "remote": {"url": "${MCP_TEST_BASE:-https://x.test}/mcp", "headers": {"Authorization": "Bearer ${MCP_TEST_TOKEN}"}},
        "local": {"command": "sh", "args": ["-c", "echo ${mcp_test_loop}"], "env": {"KEY": "${MCP_TEST_UNSET}"}},
        "off": {"command": "x", "env": {"KEY": "${MCP_TEST_UNSET}"}, "enabled": False},
    }}))
    found = {item.name: item for item in load_mcp_config(path, include_disabled=True, include_invalid=True)}
    assert found["remote"].url == "https://x.test/mcp"
    assert found["remote"].headers == {"Authorization": "Bearer abc"}
    assert "abc" in " ".join(found["remote"].secrets())
    assert "env.KEY: MCP_TEST_UNSET is not set" in found["local"].problem
    assert found["off"].problem == ""
    user_mcp_config_path().parent.mkdir(parents=True, exist_ok=True)
    user_mcp_config_path().write_text(path.read_text())
    assert any("MCP_TEST_UNSET is not set" in check.detail for check in doctor.diagnose(tmp_path))
    assert "${MCP_TEST_TOKEN}" in user_mcp_config_path().read_text()
