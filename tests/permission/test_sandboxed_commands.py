"""``acceptEdits``, the shipped mode, runs offline sandbox commands without asking."""

import pytest

from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.resolver import (
    PermissionPolicy,
    PermissionResolver,
)
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import MatchContext, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity, ToolAccess
from wright.infrastructure.config.permission_store import (
    FilePermissionRepository,
    packaged_permission_document,
)
from wright.infrastructure.runtime import LocalExecutionBackend
from wright.infrastructure.tools.command import execute_command_tool


def decide(operations=("shell",), mode="acceptEdits", subject="make build", in_scope=True, execution_mode="sandbox",
           settings=None, interaction="agent"):
    return PermissionPolicy(settings or PermissionSettings(mode=mode)).evaluate(
        ToolAccess(frozenset(operations)), tool_name="shell", subject=subject, in_scope=in_scope,
        context=MatchContext(execution_mode=execution_mode), interaction_mode=interaction, permission_mode=mode,
    )


def test_a_sandboxed_command_runs():
    decision, _reason, source, code, _params = decide()
    assert (decision, source, code) == ("allow", "mode", "permission.sandboxed_command")


@pytest.mark.parametrize("changes", [
    {"mode": "default"},
    {"mode": "auto"},  # its reviewer reads the command first
    {"execution_mode": "host"},
    {"in_scope": False},
    {"operations": ("shell", "network")},
    {"operations": ("shell", "persistent_write")},
])
def test_everything_else_still_asks(changes):
    assert decide(**changes)[0] == "ask"


@pytest.mark.parametrize("interaction", ["plan", "ask"])
def test_read_only_modes_still_refuse(interaction):
    assert decide(interaction=interaction)[0] == "deny"


def test_the_shipped_mode_and_a_file_that_names_none():
    assert packaged_permission_document()["mode"] == "acceptEdits"
    assert PermissionSettings.from_dict({"version": 2}).mode == "default"


@pytest.mark.parametrize(("command", "decision"), [
    ("make build", "allow"),
    ("rm -rf build", "ask"),
    ("make && rm -rf build", "ask"),
    ("sudo make install", "ask"),
    ("git push origin main", "ask"),
    ("rm -rf /", "deny"),
])
def test_a_new_installation(tmp_path, command, decision):
    settings, _protected = FilePermissionRepository(tmp_path).read()
    prepared = PermissionResolver(PermissionPolicy(settings)).prepare(
        ToolCall("shell", {"command": command}, "c"), execute_command_tool,
        backend=LocalExecutionBackend(tmp_path, lambda: tmp_path), scope=AccessScope(tmp_path), identity=InvocationIdentity("s"),
    )
    assert prepared.decision == decision
