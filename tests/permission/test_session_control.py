"""Starting or stopping work inside the session is not a question; Plan mode and the person's rules still hold."""

import pytest

from wright.domain.model.tool import ToolAccess, ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy.permission.resolver import (
    PermissionPolicy,
    PermissionResolver,
)
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity
from wright.infrastructure.runtime import LocalExecutionBackend


@pytest.mark.parametrize(("mode", "operations", "rules", "decision"), [
    ("default", {"execution_control"}, {}, "allow"),
    ("acceptEdits", {"execution_control"}, {}, "allow"),
    ("auto", {"execution_control"}, {}, "ask"),  # its reviewer reads the task
    ("default", {"execution_control"}, {"ask": [PermissionRule("spawn_agent")]}, "ask"),
    ("default", {"execution_control"}, {"deny": [PermissionRule("spawn_agent")]}, "deny"),
    ("default", {"execution_control", "persistent_write"}, {}, "ask"),
])
def test_control_of_the_sessions_own_work(tmp_path, mode, operations, rules, decision):
    tool = Tool(name="spawn_agent", description="", parameters={"type": "object"}, call=lambda *_: ToolResult.success("ok"),
                access_descriptor=lambda _: ToolAccess(frozenset(operations)))
    resolver = PermissionResolver(PermissionPolicy(PermissionSettings(mode=mode, **{k: tuple(v) for k, v in rules.items()})))
    found = resolver.prepare(ToolCall("spawn_agent", {}, "c"), tool, backend=LocalExecutionBackend(tmp_path, lambda: tmp_path),
                             scope=AccessScope(tmp_path), identity=InvocationIdentity("s"))
    assert found.decision == decision
