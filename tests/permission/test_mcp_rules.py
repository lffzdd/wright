"""MCP tools: asked about once, then answered by a rule for the tool, a server, or bypass."""

import pytest
from scripts.generate_permission_fixtures import FixturePaths

from wright.application.permission.workflow import AuthorizationWorkflow
from wright.domain.model.tool import ToolAccess, ToolCall
from wright.domain.model.tool_definition import Tool
from wright.domain.policy.permission.auto_review import reviewable_question
from wright.domain.policy.permission.resolver import PermissionPolicy
from wright.domain.policy.permission.scope import AccessScope
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import InvocationIdentity, PermissionResponse


def resolve(server="github", name="create_issue", *, choice="deny", rules=(), mode="default", interaction="agent", **settings):
    tool = Tool(name=f"mcp__{server}__{name}", description="", parameters={"type": "object"}, call=lambda _args, _runtime: None,
                access_descriptor=lambda _args: ToolAccess(frozenset({"external_unknown"}), subject=f"{server}:{name}",
                                                           risk_flags=("external_mcp",)))
    asked = []

    def answer(request):
        asked.append(request.prompt)
        return PermissionResponse(choice)

    backend = FixturePaths()
    configured = PermissionSettings(**{effect: tuple(PermissionRule.parse(text, effect=effect) for text in texts)
                                       for effect, texts in settings.items()})
    result = AuthorizationWorkflow(PermissionPolicy(configured), answer).resolve(
        ToolCall(tool.name, {}, "c1"), tool, backend=backend, scope=AccessScope(backend.cwd().value),
        identity=InvocationIdentity("s"), session_rules=tuple(rules), permission_mode=mode, interaction_mode=interaction,
    )
    return result, asked


def test_a_tool_can_be_remembered_alone_or_with_its_server():
    _, (prompt,) = resolve()
    assert prompt.reason_code == "permission.external_tool" and reviewable_question(prompt.reason_code)
    (tool,) = resolve(choice="allow_session_rule")[0].changes.session_rules
    (server,) = resolve(choice="allow_session_mcp_server")[0].changes.session_rules
    assert (tool.tool_name, server.tool_name) == ("mcp__github__create_issue", "mcp__github__*")
    for rule in (tool, server):
        assert PermissionRule.from_mapping(rule.to_persistent()) == rule
        assert resolve(rules=(rule,))[0].decision == "allow"
        assert resolve("gitlab", rules=(rule,))[0].decision == "deny"
    assert resolve(name="delete_repo", rules=(tool,))[0].decision == "deny"
    assert resolve(name="delete_repo", rules=(server,))[0].decision == "allow"


@pytest.mark.parametrize("text", ["mcp__github__create_issue", "mcp__github__create_*", "mcp__github__*", "mcp__github", "mcp__*"])
def test_configured_rules_allow_and_deny(text):
    result, asked = resolve(allow=[text])
    assert result.decision == "allow" and not asked
    result, asked = resolve(deny=[text], allow=["mcp__*"], mode="bypass")
    assert result.decision == "deny" and not asked
    assert resolve(ask=[text], allow=["mcp__*"], mode="bypass")[1]


def test_a_rule_for_a_server_allows_nothing_of_one_with_a_longer_name():
    assert resolve("a__b", "x", allow=["mcp__a__*"])[0].decision == "deny"
    assert resolve("a__b", "x", allow=["mcp__a__b__*"])[0].decision == "allow"
    result, asked = resolve("a__b", "x", deny=["mcp__a__*"], mode="bypass")
    assert result.decision == "deny" and not asked
    (rule,) = resolve("a__b", "x", choice="allow_session_mcp_server")[0].changes.session_rules
    assert rule.tool_name == "mcp__a__b__*"


def test_modes():
    result, asked = resolve(mode="bypass")
    assert result.decision == "allow" and not asked
    assert resolve(mode="acceptEdits")[1]
    result, asked = resolve(mode="bypass", interaction="plan")
    assert result.decision == "deny" and not asked
