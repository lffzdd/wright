"""Serving on a port of this computer is approved like any command; the question names the port."""

import pytest
from scripts.generate_permission_fixtures import FixturePaths

from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.auto_review import reviewable_question
from wright.domain.policy.permission.resolver import PermissionPolicy
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity, PermissionResponse
from wright.infrastructure.tools.command import execute_command_tool


def resolve(arguments, *, choice="deny", rules=(), mode="default", interaction="agent", execution_mode="sandbox"):
    asked = []

    def answer(request):
        asked.append(request.prompt)
        return PermissionResponse(choice)

    backend = FixturePaths()
    policy = PermissionPolicy(PermissionSettings())
    result = AuthorizationWorkflow(policy, answer, execution_mode=execution_mode).resolve(
        ToolCall("shell", arguments, "c1"), execute_command_tool, backend=backend, scope=AccessScope(backend.cwd().value),
        identity=InvocationIdentity("s"), session_rules=tuple(rules), permission_mode=mode, interaction_mode=interaction,
    )
    return result, asked


SERVE = {"command": "python3 -m http.server 5173", "ports": [5173]}


def test_the_question_names_the_port_and_the_grant_carries_it():
    result, (prompt,) = resolve(SERVE, choice="allow_once")
    assert prompt.reason_code == "permission.local_server" and dict(prompt.reason_params) == {"ports": "5173"}
    assert result.decision == "allow" and result.grant.listen_ports == (5173,)
    assert resolve({"command": "echo hi"}, choice="allow_once")[0].grant.listen_ports == ()


def test_allowing_the_program_or_the_command_covers_its_servers():
    for choice in ("allow_session_command_executable", "allow_session_rule"):
        (rule,) = resolve(SERVE, choice=choice)[0].changes.session_rules
        again, asked = resolve(SERVE, rules=(rule,))
        assert again.decision == "allow" and not asked and again.grant.listen_ports == (5173,)


def test_a_rule_saved_with_ports_by_an_earlier_version_still_works():
    (rule,) = resolve(SERVE, choice="allow_session_rule")[0].changes.session_rules
    assert PermissionRule.from_mapping({**rule.to_persistent(), "ports": ["5173"]}) == rule


def test_modes():
    assert resolve(SERVE, mode="bypass")[0].decision == "allow"
    # On the host nothing confines the program, whatever the mode.
    assert resolve(SERVE, mode="bypass", execution_mode="host")[0].decision == "deny"
    assert resolve(SERVE, mode="acceptEdits")[0].decision == "allow"
    assert resolve(SERVE, mode="acceptEdits", execution_mode="host")[1]
    assert resolve(SERVE, mode="default")[1]
    assert resolve(SERVE, interaction="plan", choice="allow_once")[0].decision == "deny"
    assert reviewable_question("permission.local_server")


@pytest.mark.parametrize("ports", [[80], [70000], ["5173"], [True], list(range(5000, 5009)), 5173])
def test_ports_that_cannot_be_served_are_refused(ports):
    result, asked = resolve({**SERVE, "ports": ports}, choice="allow_once")
    assert result.decision == "deny" and not asked and "ports" in result.reason
