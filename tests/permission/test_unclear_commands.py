"""A command that a deny rule only may cover is a question; one that it certainly covers is refused."""

import sys

import pytest

from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.resolver import (
    PermissionPolicy,
    PermissionResolver,
)
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity
from wright.infrastructure.runtime import LocalExecutionBackend
from wright.infrastructure.tools.command import execute_command_tool

STOCK = PermissionRule("shell", "rm -* /", kind="shell", pattern="rm -* /", source="builtin")
OWN = PermissionRule("shell", "terraform destroy*", kind="shell", pattern="terraform destroy*")
UNCLEAR = "$(cat command) -rf /"


def prepare(tmp_path, command, *deny, mode="default", allow=()):
    settings = PermissionSettings(mode=mode, deny=deny, allow=allow)
    return PermissionResolver(PermissionPolicy(settings)).prepare(
        ToolCall("shell", {"command": command}, "c"), execute_command_tool,
        backend=LocalExecutionBackend(tmp_path, lambda: tmp_path), scope=AccessScope(tmp_path), identity=InvocationIdentity("s"),
    )


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "auto", "bypass"])
def test_no_mode_skips_the_question_or_lifts_the_rule(tmp_path, mode):
    unclear = prepare(tmp_path, UNCLEAR, STOCK, OWN, mode=mode, allow=(PermissionRule("shell"),))
    assert (unclear.decision, unclear.reason_code) == ("ask", "permission.unclear_command")
    certain = prepare(tmp_path, f"{UNCLEAR}; rm -rf /", STOCK, mode=mode)
    assert (certain.decision, certain.reason_code) == ("deny", "permission.deny_rule")


@pytest.mark.skipif(sys.platform == "win32", reason="PowerShell commands are not taken apart")
def test_the_sandbox_answers_for_what_a_stock_rule_only_may_cover(tmp_path):
    assert prepare(tmp_path, UNCLEAR, STOCK, mode="acceptEdits").decision == "allow"


def test_a_rule_for_the_whole_tool_always_refuses(tmp_path):
    assert prepare(tmp_path, UNCLEAR, PermissionRule("shell")).decision == "deny"


def test_only_the_user_answers_for_a_rule_of_their_own(tmp_path):
    assert prepare(tmp_path, UNCLEAR, STOCK, mode="auto").reviewable  # as any command in this mode
    assert not prepare(tmp_path, UNCLEAR, STOCK, OWN, mode="auto").reviewable
