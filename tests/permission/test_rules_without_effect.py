"""A rule that names no tool never applies. The person is told, and nothing else changes."""

import ast
import importlib
import json
import pkgutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import wright
from wright.application.composition import doctor
from wright.application.composition.capabilities import local_permission_service
from wright.application.composition.settings import permission_defaults
from wright.application.session.runner import SessionRunner
from wright.application.session_runtime.publisher import DisplayFold
from wright.core.paths import user_permission_settings_path
from wright.domain.model.session import Session
from wright.domain.model.tool_definition import Tool
from wright.domain.model.tool_names import BUILTIN_TOOL_NAMES
from wright.domain.policy.permission.rule_names import names_a_tool, suggested_rule
from wright.domain.policy.permission.settings import PermissionRule
from wright.interfaces import oneshot


def _write(**rules):
    path = user_permission_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 2, "permissions": rules}), encoding="utf-8")


@pytest.mark.parametrize(("text", "meant"), [
    ("Read(.env)", "read(.env)"),
    ("Read(./secrets/**)", "read(./secrets/**)"),
    ("raed(.env)", "read(.env)"),
    ("Bash(git push:*)", "shell(git push *)"),
    ("Bash", "shell"),
    ("MultiEdit(src/*)", "edit(src/*)"),
    ("NotebookEdit", "notebook_edit"),
    ("WebFetch", "web_fetch"),
    ("WebFetch(domain:example.com)", "network(example.com)"),
    ("WebFetch(https://example.com/*)", ""),  # Wright has no such rule
    ("Read(~/.ssh/**)", ""),
    ("*", ""),
    ("deploy(x)", ""),
    ("mcp__git*", ""),
    ("mcp__github__*_issue", ""),
])
def test_a_rule_for_no_tool_is_found_and_corrected_where_the_meaning_is_clear(text, meant):
    rule = PermissionRule.parse(text, effect="deny")
    assert not names_a_tool(rule)
    assert suggested_rule(rule, "deny") == meant
    if meant:
        assert names_a_tool(PermissionRule.parse(meant, effect="deny"))


@pytest.mark.parametrize("text", [
    "read(.env)", "read", "read_file(.env)", "execute_command(rm *)", "shell(sudo *)", "network(example.com)",
    "web_fetch(http://*)", "http_request(http://*)", "ls", "mcp__github__create_issue", "mcp__my_server__a__b", "call_tool",
    "mcp__github", "mcp__github__*", "mcp__github__get_*", "mcp__*",
])
def test_a_rule_for_a_tool_is_left_alone(text):
    assert names_a_tool(PermissionRule.parse(text, effect="deny"))


def test_the_list_of_tools_is_complete():
    found = set()
    for info in pkgutil.walk_packages(wright.__path__, "wright."):
        if info.name.endswith("__main__"):
            continue
        source = Path(info.module_finder.path, info.name.rpartition(".")[2] + ".py")
        if not source.is_file() or "Tool(" not in (text := source.read_text(encoding="utf-8")):
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Tool":
                found |= {item.value.value for item in node.keywords
                          if item.arg == "name" and isinstance(item.value, ast.Constant)}
        found |= {item.name for item in vars(importlib.import_module(info.name)).values() if isinstance(item, Tool)}
    assert len(found) > 30
    assert found <= BUILTIN_TOOL_NAMES


def test_the_built_in_rules_all_name_a_tool(tmp_path):
    assert not [row["text"] for row in permission_defaults(tmp_path).describe()["rules"] if row.get("no_effect")]


def test_settings_and_doctor_show_the_rule_and_what_it_probably_meant(tmp_path):
    _write(deny=["Read(.env)", "read(.key)"])
    rows = {row["text"]: row for row in permission_defaults(tmp_path).describe()["rules"]}
    assert (rows["Read(.env)"]["no_effect"], rows["Read(.env)"]["suggestion"]) == (True, "read(.env)")
    assert (rows["read(.key)"]["no_effect"], rows["read(.key)"]["suggestion"]) == (False, "")
    found = [check for check in doctor.diagnose(tmp_path) if check.name == "permissions"]
    assert [(check.status, "did you mean read(.env)?" in check.detail) for check in found] == [(doctor.WARNING, True)]


def _opened(tmp_path):
    events = []
    runner = SessionRunner.__new__(SessionRunner)
    runner.runtime = SimpleNamespace(
        permissions=local_permission_service(tmp_path), session_state=Session.create("s", tmp_path),
        publisher=SimpleNamespace(publish=lambda kind, payload: events.append(SimpleNamespace(type=kind, payload=payload))),
    )
    runner._report_rules_without_effect()
    return events


def test_opening_a_session_tells_of_deny_and_ask_rules_only(tmp_path):
    _write(deny=["Read(.env)"], ask=["mcp__git*"], allow=["Grep"])
    event, = _opened(tmp_path)
    assert event.payload["code"] == "notice.rules_without_effect"
    assert event.payload["params"] == {"rules": "Read(.env) → read(.env); mcp__git*"}
    # ``wright -p`` prints it on standard error.
    assert "Read(.env) → read(.env)" in oneshot._trouble(event)


def test_the_notice_stays_for_the_first_turn_only(tmp_path):
    _write(deny=["Read(.env)"])
    fold, codes = DisplayFold(), []
    for event in (*_opened(tmp_path), *(SimpleNamespace(type="turn.started", payload={"prompt": "go"}) for _ in range(2))):
        fold.apply(SimpleNamespace(event_id="e", turn_id="t", emitted_at="", **vars(event)))
        codes.append([item["code"] for item in fold.notices])
    assert codes == [["notice.rules_without_effect"], ["notice.rules_without_effect"], []]


def test_nothing_is_said_when_every_rule_names_a_tool(tmp_path):
    _write(deny=["read(.env)"])
    assert _opened(tmp_path) == []
