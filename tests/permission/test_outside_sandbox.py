"""One command of a sandboxed session that asks to run outside the sandbox."""

import sys
from dataclasses import replace

import pytest

from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.model.session import Session
from wright.domain.model.session.authorization import SessionAuthorization
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.rule_names import rule_for_run
from wright.domain.policy.permission.settings import PermissionRule
from wright.domain.policy.permission.types import (
    PermissionResponse,
    PermissionSubject,
)
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.runtime import LocalExecutionBackend
from wright.infrastructure.tools.command import execute_command_tool

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="command rules are POSIX only")


@pytest.fixture
def authorize(tmp_path):
    session = Session.create("outside", tmp_path)
    service = PermissionService(FilePermissionRepository(tmp_path))
    backend = LocalExecutionBackend(tmp_path, lambda: tmp_path)
    tool = execute_command_tool
    subject = PermissionSubject(tool.name, False, tool.describe_access, lambda _: None, tool.approval_details)
    asked = []

    def run(command, *, answer="deny", mode="acceptEdits", outside=True, **arguments):
        def handler(request):
            asked.append(request.prompt)
            return PermissionResponse(answer)

        asked.clear()
        session.authorization.set_modes(permission_mode=mode, interaction_mode="agent")
        call = ToolCall("shell", {"command": command, **({"outside_sandbox": True} if outside else {}), **arguments}, "call")
        invocation = service.authorize(session, call, subject, backend=backend, workflow=AuthorizationWorkflow(approval_handler=handler))
        return invocation.resolution, list(asked)

    run.session, run.service = session, service
    return run


@pytest.mark.parametrize("mode", ["default", "acceptEdits", "bypass"])
def test_every_mode_asks_and_the_question_says_so(authorize, mode):
    result, asked = authorize("ls", mode=mode)
    assert result.decision == "deny"
    assert (asked[0].execution_mode, asked[0].reason_code) == ("host", "permission.outside_sandbox")


def test_an_approval_holds_for_this_command_and_leaves_the_session_sandboxed(authorize):
    result, _ = authorize("ls", answer="allow_once", network=True)
    assert result.grant.execution_mode == "host"
    assert authorize.session.execution_mode == "sandbox"
    inside, asked = authorize("ls", outside=False)
    assert inside.grant.execution_mode == "sandbox" and not asked


@posix_only
def test_what_was_allowed_inside_does_not_count_outside(authorize):
    authorize("touch a", answer="allow_session_command_executable", mode="default", outside=False)
    assert authorize("touch a", mode="default", outside=False)[0].decision == "allow"
    assert authorize("touch a")[0].decision == "deny"
    assert authorize("touch a && touch b")[0].decision == "deny"
    authorize.session.authorization.add_rule(PermissionRule("shell", id="whole-tool"))
    assert authorize("touch a")[0].decision == "deny"


@posix_only
def test_a_program_remembered_outside_is_not_asked_about_again(authorize):
    authorize("touch a", answer="allow_session_command_executable")
    result, asked = authorize("touch b")
    assert result.decision == "allow" and result.grant.execution_mode == "host" and not asked
    assert authorize("touch b && touch c")[0].decision == "allow"
    assert authorize("touch b && ls")[0].decision == "deny"


@pytest.mark.parametrize(("rule", "command", "decision"), [
    ("outside_sandbox(gh pr *)", "gh pr view 3", "allow"),
    ("outside_sandbox(gh pr *)", "gh auth token", "deny"),
    ("outside_sandbox(gh pr *)", "gh pr view 3 && ls", "deny"),
    ("shell(gh *)", "gh pr view 3", "deny"),
    ("shell", "gh pr view 3", "deny"),
])
def test_a_run_allows_it_only_with_a_rule_of_its_own(authorize, rule, command, decision):
    authorize.session.authorization.bind_parent(
        SessionAuthorization("once", permission_mode="bypass", overlay=True, run_allow=(rule_for_run(rule, "allow"),)))
    assert authorize(command, mode="bypass")[0].decision == decision


def test_a_deny_rule_and_plan_mode_come_first(authorize):
    authorize.session.authorization.bind_parent(
        SessionAuthorization("once", overlay=True, run_deny=(rule_for_run("shell(gh *)", "deny"),)))
    result, asked = authorize("gh pr view 3", answer="allow_once")
    assert result.decision == "deny" and not asked
    result, asked = authorize("ls", answer="allow_once", mode="plan")
    assert result.decision == "deny" and not asked


def test_a_deny_rule_about_outside_leaves_the_sandbox_alone(authorize):
    authorize.session.authorization.bind_parent(
        SessionAuthorization("once", overlay=True, run_deny=(rule_for_run("outside_sandbox(ls *)", "deny"),)))
    assert authorize("ls a", outside=False)[0].decision == "allow"
    result, asked = authorize("ls a", answer="allow_once")
    assert result.decision == "deny" and not asked


def test_the_rule_survives_being_saved():
    rule = replace(PermissionRule.parse("outside_sandbox(gh *)"), lifetime="session")
    assert PermissionRule.from_persistent(rule.to_persistent()).execution_mode == "host"
