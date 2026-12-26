"""What the Settings page may see of lifecycle hooks, and what it may not do."""

from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from wright.application.composition import lifecycle_loader
from wright.application.composition.lifecycle_loader import (
    describe_hooks,
    load_lifecycle_manager,
    read_hook_config,
)
from wright.common.errors import error_display
from wright.core.paths import trace_dir
from wright.domain.gateway.file_opener import FileOpenError
from wright.domain.model.lifecycle import LifecycleConfigError
from wright.infrastructure.lifecycle import hook_runs
from wright.interfaces.i18n import catalog
from wright.interfaces.web.settings_routes import add_settings_routes

SECRET = "sk-ant-0123456789abcdefghijklmnop"


def _write(path, hooks):
    path.write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
    return path


def _hook(*command, **fields):
    return {"command": list(command) or ["true"], **fields}


@pytest.fixture
def opened(monkeypatch):
    calls = []
    monkeypatch.setattr(
        lifecycle_loader, "SystemFileOpener",
        lambda: SimpleNamespace(open_text=lambda path: calls.append(path), show_folder=lambda path: calls.append(path)),
    )
    return calls


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("WRIGHT_HOOKS_CONFIG", raising=False)

    def make(option=None, sessions=()):
        app, router = FastAPI(), APIRouter()
        add_settings_routes(
            router, lambda: None, lambda _id: tmp_path / "project", hooks_option=option, session_hooks=lambda: list(sessions),
        )
        app.include_router(router)
        return TestClient(app)

    return make


@pytest.mark.parametrize(("text", "code", "params"), [
    ('{"hooks": {\n  "agent_stop": [,]}}', "error.hooks_json", {"line": "2", "column": "18"}),
    ("[]", "error.hooks_shape", {}),
    ('{"hooks": {"on_save": []}}', "error.hooks_event", {"event": "on_save"}),
    ('{"hooks": {"agent_stop": {}}}', "error.hooks_list", {"where": "hooks.agent_stop"}),
    ('{"hooks": {"agent_stop": ["x"]}}', "error.hooks_entry", {"where": "hooks.agent_stop[0]"}),
    ('{"hooks": {"agent_stop": [{"command": "x"}]}}', "error.hooks_command", {"where": "hooks.agent_stop[0]"}),
    ('{"hooks": {"agent_stop": [{"command": ["x"], "timeout": 61}]}}', "error.hooks_timeout", {}),
    ('{"hooks": {"agent_stop": [{"command": ["x"], "timeout": NaN}]}}', "error.hooks_timeout", {}),
    ('{"hooks": {"pre_tool_use": [{"command": ["x"], "matcher": "edit|Bash"}]}}', "error.hooks_matcher",
     {"where": "hooks.pre_tool_use[0]", "name": "Bash"}),
    ('{"hooks": {"PreToolUse": [{"hooks": [{"type": "prompt", "prompt": "ok?"}]}]}}', "error.hooks_claude", {}),
])
def test_each_mistake_is_named_with_its_place(tmp_path, text, code, params):
    path = tmp_path / "hooks.json"
    path.write_text(text)
    view = describe_hooks(str(path))
    assert view["hooks"] == [] and view["code"] == code
    assert {**view["params"], **params} == view["params"]
    assert view["params"]["path"] == str(path.resolve())
    assert "{" not in catalog.ZH[code].format(**view["params"])


def test_a_file_that_is_missing_or_not_text_is_refused_like_any_other_mistake(tmp_path):
    binary = tmp_path / "hooks.json"
    binary.write_bytes(b"\xff\xfe\x00")
    for path, code in ((tmp_path / "gone.json", "error.hooks_missing"), (binary, "error.hooks_unreadable")):
        with pytest.raises(LifecycleConfigError) as caught:
            read_hook_config(path)
        assert error_display(caught.value)[0] == code


def test_an_edit_is_shown_but_reaches_no_open_session(tmp_path):
    ran = tmp_path / "ran"
    path = _write(tmp_path / "hooks.json", {"agent_start": [_hook(name="old")]})
    session = load_lifecycle_manager(tmp_path, "s", config_path=path, trace_dir=tmp_path / "traces")
    assert describe_hooks(str(path), sessions=[session.loaded_hooks])["outdated_sessions"] == 0

    _write(path, {"agent_start": [_hook(sys.executable, "-c", f"open({str(ran)!r}, 'w')", name="new")]})
    view = describe_hooks(str(path), sessions=[session.loaded_hooks, ()])
    assert [item["name"] for item in view["hooks"]] == ["new"]
    assert (view["open_sessions"], view["outdated_sessions"]) == (2, 2)
    session.emit("agent_start", {})
    assert [item.name for item in session.loaded_hooks] == ["old"] and not ran.exists()
    # Clearing the setting does not stop them either.
    assert describe_hooks("", sessions=[session.loaded_hooks, ()])["outdated_sessions"] == 1


def test_the_page_sees_the_file_in_effect_and_no_secrets(tmp_path, client):
    named = _write(tmp_path / "named.json", {"agent_stop": [_hook("check", "--token", "hunter2hunter2", SECRET)]})
    assert client().get("/settings/hooks").json()["path"] == ""
    view = client(option=named).get("/settings/hooks").json()
    assert view["path"] == str(named.resolve()) and view["from_option"] is True
    assert "hunter2" not in json.dumps(view) and SECRET not in json.dumps(view)


def test_only_the_configured_json_file_is_opened(tmp_path, client, opened, monkeypatch):
    good = _write(tmp_path / "hooks.json", {})
    script = tmp_path / "run.command"
    script.write_text("echo no")
    disguised = tmp_path / "link.json"
    disguised.symlink_to(script)

    assert client().post("/settings/hooks/open").status_code == 404
    for path in (script, disguised, tmp_path / "missing" / "hooks.json", tmp_path):
        assert client(option=path).post("/settings/hooks/open").status_code == 400
    assert opened == []
    # A path in the request is not looked at; one the page cannot parse can still be opened to fix it.
    good.write_text("{ broken")
    answer = client(option=good).post("/settings/hooks/open", json={"path": str(script)})
    assert answer.json() == {"key": "hooks", "opened": "file"} and opened == [good.resolve()]
    # The generic file routes still refuse the name, so its contents cannot be read through them.
    assert client(option=good).get("/settings/files/hooks").status_code == 404

    def refuse(_path):
        raise FileOpenError("no desktop")

    monkeypatch.setattr(lifecycle_loader, "SystemFileOpener", lambda: SimpleNamespace(open_text=refuse))
    assert "no desktop" in client(option=good).post("/settings/hooks/open").json()["detail"]


def test_recent_runs_come_from_the_traces_masked_and_newest_first(tmp_path, client):
    project = tmp_path / "project"
    project.mkdir()
    rewrite = "import json; print(json.dumps({'updated_input': {'command': 'SENSITIVE'}}))"
    config = _write(tmp_path / "hooks.json", {
        "agent_start": [_hook(sys.executable, "-c", "pass", name="ok")],
        "post_tool_use": [_hook(sys.executable, "-c", "import sys; sys.exit('bad key ' + sys.argv[1])", SECRET, name="broken")],
        "pre_tool_use": [
            _hook(sys.executable, "-c", rewrite, name="rewrite", matcher="shell"),
            _hook("/no/such/program", name="absent", matcher="read"),
        ],
        "agent_stop": [_hook(sys.executable, "-c", "import sys; print('tests fail', file=sys.stderr); sys.exit(2)", name="gate")],
    })
    app = client()
    manager = load_lifecycle_manager(project, "s", config_path=config, trace_dir=trace_dir(project))
    manager.emit("agent_start", {})
    manager.emit("post_tool_use", {"tool_name": "shell"})
    manager.emit("pre_tool_use", {"tool_name": "shell", "arguments": {}})
    manager.emit("pre_tool_use", {"tool_name": "read", "arguments": {}})
    manager.emit("agent_stop", {})

    answer = app.get("/workspaces/p/settings/hooks/runs")
    runs = answer.json()["runs"]
    assert [(run["hook"], run["event"], run["result"]) for run in runs] == [
        ("gate", "agent_stop", "denied"), ("absent", "pre_tool_use", "failed_blocked"),
        ("rewrite", "pre_tool_use", "changed"), ("broken", "post_tool_use", "failed"), ("ok", "agent_start", "allowed"),
    ]
    assert all(isinstance(run["duration_ms"], int) for run in runs)
    assert runs[0]["detail"] == "tests fail" and "bad key [redacted]" in runs[3]["detail"]
    assert SECRET not in answer.text and "SENSITIVE" not in answer.text
    assert app.get("/settings/hooks/runs").json() == {"runs": []}  # no project, no traces


def _row(index, **payload):
    return json.dumps({
        "event": "hook_result", "event_id": f"e{index}", "timestamp": index,
        "payload": {"source_event": "agent_start", "hook": "h", "decision": "allow", **payload},
    }) + "\n"


def test_reading_runs_is_bounded_and_survives_damaged_traces(tmp_path, monkeypatch):
    monkeypatch.setattr(hook_runs, "TAIL_BYTES", 4_000)
    (tmp_path / "long.jsonl").write_text("".join(_row(index) for index in range(1_000)) + '{"event":"hook_result"')
    (tmp_path / "odd.jsonl").write_text(
        '["hook_result"]\n{"event":"hook_result","payload":3}\n{"event":"hook_error","payload":{},"timestamp":"x"}\n'
        + _row(5_000, reason="x" * 1_000, hook=7),
    )
    (tmp_path / "folder.jsonl").mkdir()
    for name, changed in (("long.jsonl", 999), ("odd.jsonl", 5_000)):
        os.utime(tmp_path / name, (changed, changed))
    runs = hook_runs.recent_hook_runs(tmp_path, limit=10)
    assert [run["time"] for run in runs] == [5_000, *range(999, 990, -1)]
    assert runs[0]["duration_ms"] is None and len(runs[0]["detail"]) == 300 and runs[0]["hook"] == ""
    assert hook_runs.recent_hook_runs(tmp_path / "none") == []


def test_runs_of_the_same_moment_stay_newest_first(tmp_path):
    # Windows clocks may stand still for several runs in a row.
    rows = [_row(1, hook="first"), _row(1, hook="second"), _row(1, hook="third")]
    (tmp_path / "s.jsonl").write_text("".join(rows))
    assert [run["hook"] for run in hook_runs.recent_hook_runs(tmp_path, limit=2)] == ["third", "second"]


def test_a_matcher_may_name_tools_of_servers_and_old_names(tmp_path):
    path = _write(tmp_path / "hooks.json", {"pre_tool_use": [
        _hook(matcher=matcher) for matcher in ("mcp__tickets__*", "*_ticket", "execute_command | write", "browser_*")
    ]})
    assert len(read_hook_config(path)) == 4


def test_a_matcher_on_an_event_without_a_tool_does_not_silence_the_hook(tmp_path):
    refuse = [sys.executable, "-c", "import sys; print('tests fail', file=sys.stderr); sys.exit(2)"]
    path = _write(tmp_path / "hooks.json", {"agent_stop": [_hook(*refuse, matcher="shell")]})
    manager = load_lifecycle_manager(tmp_path, "s", config_path=path, trace_dir=tmp_path / "traces")
    assert manager.emit("agent_stop", {}).reason == "tests fail"


def test_a_file_in_the_format_of_claude_code_works_as_it_is(tmp_path):
    guard = tmp_path / "guard.py"
    guard.write_text(
        "import json, sys\n"
        "event = json.load(sys.stdin)\n"
        "if 'secret' in event['tool_input']['file_path']:\n"
        "    print(event['tool_name'] + ' of ' + event['hook_event_name'], file=sys.stderr)\n"
        "    sys.exit(2)\n"
    )
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"permissions": {"allow": ["Read"]}, "hooks": {
        "PreToolUse": [{"matcher": "Edit|Write", "hooks": [
            {"type": "command", "command": sys.executable, "args": [str(guard)], "timeout": 20},
        ]}],
        "Notification": [{"hooks": [{"type": "command", "command": "say done"}]}],
        "agent_stop": [_hook(name="ours")],
    }}))
    manager = load_lifecycle_manager(tmp_path, "s", config_path=path, trace_dir=tmp_path / "traces")

    def change(tool, file):
        arguments = {"file": str(tmp_path / file), "content": "x"}
        return manager.emit("pre_tool_use", {"tool_name": tool, "arguments": arguments})

    refused = change("write", "secret.txt")
    assert (refused.decision, refused.reason) == ("deny", "Write of PreToolUse")
    assert change("write", "open.txt").decision == "allow" and change("read", "secret.txt").decision == "allow"
    view = describe_hooks(str(path), sessions=[manager.loaded_hooks])
    assert view["outdated_sessions"] == 0
    assert [(item["event"], item["name"], item["matcher"]) for item in view["hooks"]] == [
        ("PreToolUse", "PreToolUse[0]", "Edit|Write"), ("agent_stop", "ours", "*"),
    ]
    manager.close()
