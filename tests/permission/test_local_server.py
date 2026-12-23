"""Serving on a port of this computer is approved with its port, not with the command alone."""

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


def test_allowing_the_program_does_not_allow_a_port():
    (program,) = resolve({"command": SERVE["command"]}, choice="allow_session_command_executable")[0].changes.session_rules
    assert program.kind == "command" and resolve({"command": SERVE["command"]}, rules=(program,))[0].decision == "allow"
    result, asked = resolve(SERVE, rules=(program,))
    assert result.decision == "deny" and asked[0].reason_code == "permission.local_server"
    # Nor is the program offered: the answer would not cover the next start.
    assert not any("command" in choice.id for choice in asked[0].choices)


def test_a_remembered_server_covers_its_own_ports_only():
    first, (prompt,) = resolve(SERVE, choice="allow_session_rule")
    (rule,) = first.changes.session_rules
    assert rule.ports == ("5173",) and PermissionRule.from_mapping(rule.to_persistent()) == rule
    assert "localhost:5173" in next(choice for choice in prompt.choices if choice.id == "allow_session_rule").scope
    again, asked = resolve(SERVE, rules=(rule,))
    assert again.decision == "allow" and not asked and again.grant.listen_ports == (5173,)
    for ports in ([8000], [5173, 8000]):
        assert resolve({**SERVE, "ports": ports}, rules=(rule,))[0].decision == "deny"


def test_a_remembered_command_without_a_port_does_not_gain_one():
    (rule,) = resolve({"command": SERVE["command"]}, choice="allow_session_rule")[0].changes.session_rules
    assert resolve(SERVE, rules=(rule,))[0].decision == "deny"


def test_modes():
    assert resolve(SERVE, mode="bypass")[0].decision == "allow"
    # On the host nothing confines the program, whatever the mode.
    assert resolve(SERVE, mode="bypass", execution_mode="host")[0].decision == "deny"
    assert resolve(SERVE, mode="acceptEdits")[1]
    assert resolve(SERVE, interaction="plan", choice="allow_once")[0].decision == "deny"
    assert reviewable_question("permission.local_server")


@pytest.mark.parametrize("ports", [[80], [70000], ["5173"], [True], list(range(5000, 5009)), 5173])
def test_ports_that_cannot_be_served_are_refused(ports):
    result, asked = resolve({**SERVE, "ports": ports}, choice="allow_once")
    assert result.decision == "deny" and not asked and "ports" in result.reason
