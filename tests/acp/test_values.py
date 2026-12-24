"""Translation between ACP values and Wright's own, without a process."""

from __future__ import annotations

import pytest

from wright.interfaces.acp.connection import RpcError
from wright.interfaces.acp.requests import read_mcp_servers, read_prompt
from wright.interfaces.acp.updates import (
    fenced,
    patch_diffs,
    permission_options,
    plan_entries,
    shown_call,
    tool_call,
)


def test_each_hunk_becomes_a_diff():
    patch = (
        "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n keep\n--- old\n+++ new\n"
        "@@ -10 +10,2 @@\n ten\n+eleven\n\\ No newline at end of file\n"
    )
    assert patch_diffs(patch, "/x") == [
        {"type": "diff", "path": "/x", "oldText": "keep\n-- old\n", "newText": "keep\n++ new\n"},
        {"type": "diff", "path": "/x", "oldText": "ten\n", "newText": "ten\neleven\n"},
    ]


def test_new_file_has_no_old_text():
    assert patch_diffs("@@ -0,0 +1 @@\n+hello\n", "/x")[0]["oldText"] is None


def test_lasting_grants_are_not_offered():
    choices = [
        {"id": "allow_once", "label": "Allow once"},
        {"id": "allow_session_rule", "label": "Session", "lifetime": "session", "scope": "echo *"},
        {"id": "allow_project_rule", "label": "Project", "lifetime": "project"},
        {"id": "allow_user_rule", "label": "User", "lifetime": "user"},
        {"id": "deny", "label": "Deny"},
    ]
    options = permission_options({"choices": choices})
    assert [(option["optionId"], option["kind"]) for option in options] == [
        ("allow_once", "allow_once"), ("allow_session_rule", "allow_always"), ("deny", "reject_once"),
    ]
    assert options[1]["name"].endswith("echo *")


def test_wrapped_calls_show_the_tool_they_run(tmp_path):
    name, arguments = shown_call("call_tool", {"name": "read_file", "arguments": {"file": "a.py", "start_line": 3}})
    shown = tool_call("1", name, arguments, tmp_path)
    assert (shown["name"], shown["kind"], shown["title"]) == ("read", "read", "read a.py")
    assert shown["locations"] == [{"path": str(tmp_path / "a.py"), "line": 3}]


def test_output_cannot_close_its_code_block():
    assert fenced("a\n```\nb").splitlines()[0] == "````"


def test_blocked_and_skipped_steps_map_to_acp_statuses():
    steps = [{"title": "a", "status": "blocked", "note": "no key"}, {"title": "b", "status": "skipped"}]
    assert [(e["content"], e["status"]) for e in plan_entries({"steps": steps})] == [
        ("a (no key)", "pending"), ("b", "completed"),
    ]


def test_mcp_servers_take_the_form_of_mcp_json():
    servers = read_mcp_servers({"mcpServers": [
        {"name": "local", "command": "/bin/x", "args": ["-v"], "env": [{"name": "TOKEN", "value": "s"}]},
        {"type": "http", "name": "remote", "url": "https://example.test", "headers": [{"name": "A", "value": "b"}]},
    ]})
    assert servers == {
        "local": {"type": "stdio", "command": "/bin/x", "args": ["-v"], "env": {"TOKEN": "s"}},
        "remote": {"type": "http", "url": "https://example.test", "headers": {"A": "b"}},
    }


def test_a_malformed_mcp_server_is_refused_without_repeating_its_values():
    with pytest.raises(RpcError) as error:
        read_mcp_servers({"mcpServers": [{"name": "x", "command": "y", "env": [{"name": "K", "value": ["secret"]}]}]})
    assert "secret" not in error.value.message


def test_links_outside_the_project_stay_absolute(tmp_path):
    root = tmp_path.resolve() / "project"
    root.mkdir()
    outside = root.parent / "other file.py"
    text, images = read_prompt({"prompt": [
        {"type": "resource_link", "name": "o", "uri": outside.as_uri()},
        {"type": "text", "text": " and "},
        {"type": "resource_link", "name": "d", "uri": "https://example.test/doc"},
        {"type": "text", "text": " and "},
        {"type": "resource_link", "name": "l", "uri": (root / "b.py").as_uri() + "#L3-9"},
    ]}, root)
    assert (text, images) == (f"@{outside} and https://example.test/doc and @b.py#L3-9", [])
