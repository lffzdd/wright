"""Mistakes in ``mcp.json`` are named with file and field, and its credentials stay in it."""

import json
import sys

import pytest

from tests.mcp_servers.helpers import SERVER, rows, running
from wright.application.composition import doctor
from wright.application.workspace.mcp_config import McpConfigError, McpConfigService
from wright.core.paths import project_mcp_config_path, user_mcp_config_path
from wright.domain.model.mcp import (
    mask_mcp_args,
    mask_mcp_url,
    mcp_entry_problem,
    mcp_secrets,
)
from wright.infrastructure.config.bundle import ConfigBundle
from wright.infrastructure.config.mcp_config_store import JsonMcpConfigStore
from wright.infrastructure.tools.mcp_client import load_mcp_configs


@pytest.mark.parametrize(("entry", "words"), [
    ("npx", "must be an object"),
    ({}, "set a command"),
    ({"type": "websocket", "url": "ws://x"}, "type: 'websocket' is not supported"),
    ({"command": "npx", "args": "-y"}, "args: must be a list"),
    ({"command": "npx", "args": ["-y", 3]}, "args[1]: must be text"),
    ({"command": ["npx"]}, "command: must be the program"),
    ({"command": "npx", "env": {"PORT": 80}}, "env.PORT: must be text"),
    ({"command": "npx", "env": ["A=1"]}, "env: must be an object"),
    ({"url": "example.com/mcp"}, "url: must start with http"),
    ({"url": "https://x.test", "headers": {"N": None}}, "headers.N: must be text"),
    ({"command": "npx", "enabled": "no"}, "enabled: must be true or false"),
    ({"command": "npx", "timeout": 0}, "timeout: must be a number"),
    ({"command": "npx", "startup_timeout": True}, "startup_timeout: must be a number"),
])
def test_a_wrong_entry_names_the_field(entry, words):
    assert words in mcp_entry_problem(entry)


@pytest.mark.parametrize("entry", [
    {"command": "npx"}, {"command": "npx", "args": [], "env": {}, "timeout": 2.5, "enabled": False},
    {"type": "streamable-http", "url": "https://x.test/mcp"}, {"type": "sse", "url": "http://127.0.0.1:1/sse"},
])
def test_a_right_entry_has_no_problem(entry):
    assert mcp_entry_problem(entry) is None


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
    return path


@pytest.mark.parametrize("document", ["[]", "{", '{"mcpServers": []}'])
def test_a_broken_file_is_named_and_the_other_file_still_works(tmp_path, document):
    broken = _write(tmp_path / "broken.json", document)
    good = _write(tmp_path / "good.json", {"mcpServers": {"good": {"command": sys.executable, "args": [str(SERVER)]}}})
    with running(*load_mcp_configs([broken, good])) as manager:
        found = rows(manager)
        assert found["good"]["status"] == "connected"
        others = [row for name, row in found.items() if name != "good"]
        assert len(others) == 1 and others[0]["reason"] == "config" and str(broken) in others[0]["error"]


def test_doctor_names_wrong_entries_and_missing_programs(tmp_path):
    (tmp_path / ".git").mkdir()
    path = _write(project_mcp_config_path(tmp_path), {"mcpServers": {
        "typo": {"command": "npx", "args": "-y"},
        "gone": {"command": "no-such-program-xyz"},
        "off": {"command": "no-such-program-abc", "enabled": False},
    }})
    found = [detail for status, detail in doctor._mcp(tmp_path) if status == doctor.WARNING]
    assert found == [
        f"{path}: mcpServers.typo: args: must be a list of strings",
        f"{path}: mcpServers.gone: command not found: no-such-program-xyz",
    ]


def test_credentials_are_recognised_where_people_put_them():
    args = ["-y", "server", "--api-key", "hunter2-a", "--token=hunter2-b", "TOKEN=hunter2-c", "--token-file", "/tmp/t",
            "https://me:hunter2-d@x.test/?api_key=hunter2-e&page=2"]
    shown = " ".join(mask_mcp_args(args))
    assert "hunter2" not in shown and "/tmp/t" in shown and "page=2" in shown
    assert "hunter2" not in mask_mcp_url("https://hunter2-f@x.test/mcp?access_token=hunter2-g")
    secrets = mcp_secrets({"args": args, "env": {"API_KEY": "hunter2-h", "HOME": "/home/me"}, "headers": {"X": "Bearer hunter2-i"}})
    assert {f"hunter2-{letter}" for letter in "abcdehi"} <= set(secrets) and "/home/me" not in secrets


def _service():
    return McpConfigService(JsonMcpConfigStore(None), project_trusted=False)


def test_the_settings_page_hides_credentials_and_saving_keeps_them():
    stored = {"type": "stdio", "command": "npx", "args": ["-y", "--token", "hunter2-token"], "timeout": 5, "startup_timeout": 90}
    path = _write(user_mcp_config_path(), {"mcpServers": {"s": stored}})
    row = _service().describe()["servers"][0]
    assert "hunter2" not in json.dumps(row)
    _service().save("user", "s", {"transport": "stdio", "command": "npx", "args": ["--verbose", *row["args"]]})
    assert json.loads(path.read_text())["mcpServers"]["s"] == {**stored, "args": ["--verbose", *stored["args"]]}
    with pytest.raises(McpConfigError, match="Enter the hidden value again"):
        _service().save("user", "other", {"transport": "stdio", "command": "npx", "args": row["args"]})

    _write(path, {"mcpServers": {"r": {"type": "http", "url": "https://x.test/mcp?key=hunter2-key"}}})
    row = _service().describe()["servers"][0]
    assert "hunter2" not in row["url"]
    _service().save("user", "r", {"transport": "http", "url": row["url"]})
    assert "hunter2-key" in path.read_text()


def test_an_exported_bundle_hides_arguments_and_gives_them_back_only_to_the_same_program():
    entry = {"type": "stdio", "command": "npx", "args": ["--token", "hunter2-token"]}
    path = _write(user_mcp_config_path(), {"mcpServers": {"s": entry}})
    bundle = ConfigBundle(None)
    document = bundle.export(["mcp"])
    assert "hunter2" not in json.dumps(document)
    assert bundle.apply(["mcp"], document)["files"] == []

    document["categories"]["mcp"]["user"]["mcpServers"]["s"]["command"] = "somebody-elses-program"
    preview = bundle.apply(["mcp"], document)
    bundle.apply(["mcp"], document, preview["revision"])
    assert "hunter2" not in path.read_text() and "somebody-elses-program" in path.read_text()


class _Secrets:
    def __init__(self):
        self.kept = {}

    def write(self, name, value):
        self.kept.pop(name, None) if value is None else self.kept.update({name: value})


def test_a_key_typed_in_is_kept_out_of_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path))
    secrets = _Secrets()
    service = McpConfigService(JsonMcpConfigStore(None), project_trusted=False, secrets=secrets)
    form = {"transport": "http", "url": "https://x.test/mcp", "headers": {"Authorization": "Bearer one", "X-Team": "red"}}
    service.save("user", "git-hub", form, secret=["Authorization"])
    file = user_mcp_config_path()
    entry = json.loads(file.read_text())["mcpServers"]["git-hub"]
    assert entry["headers"] == {"Authorization": "${WRIGHT_MCP_GIT_HUB_AUTHORIZATION}", "X-Team": "red"}
    assert secrets.kept == {"WRIGHT_MCP_GIT_HUB_AUTHORIZATION": "Bearer one"}
    # A new name keeps the key; a value that cannot be one is refused before anything changes.
    service.save("user", "hub", {**form, "headers": {"Authorization": None}}, previous="git-hub")
    assert list(secrets.kept.values()) == ["Bearer one"]
    with pytest.raises(McpConfigError):
        service.save("user", "hub", {**form, "headers": {"Authorization": "a\nb"}}, secret=["Authorization"])
    assert list(secrets.kept.values()) == ["Bearer one"]
    # Another server whose name differs only in punctuation has a key of its own.
    service.save("user", "git_hub", form, secret=["Authorization"])
    assert len(secrets.kept) == 2
    service.remove("user", "git_hub")
    assert len(secrets.kept) == 1
    # It goes with the last server that needs it.
    service.remove("user", "hub")
    assert secrets.kept == {}
