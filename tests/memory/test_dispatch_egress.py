"""The dispatcher enforces the egress verdict before a tool runs."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.permission.test_auto_mode import ALLOW, Reviewer, Setup
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.memory import EgressHit, EgressVerdict
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy import PermissionResponse, ToolAccess
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import PermissionSubject
from wright.interfaces.acp.updates import permission_text
from wright.interfaces.i18n import present
from wright.interfaces.rendering.permission import request_rows


class FixedGuard:
    def __init__(self, verdict=None, error=None):
        self.verdict = verdict
        self.error = error
        self.calls = []

    def inspect_call(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.verdict


def _dispatcher(tmp_path, guard, handler=None, *, access=None, **workflow):
    """``access`` is what the call does; ``workflow`` goes to the workflow that decides about it."""
    ran = []
    access = access or ToolAccess.internal_read(reason="test")

    def call(args, runtime):
        ran.append(args)
        return ToolResult.success({"ok": True})

    tool = Tool("publish", "", {}, call, access_descriptor=lambda args: access)
    assembly = replace(assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path), egress_guard=guard)
    dispatcher = ToolDispatchService(
        {tool.name: tool}, assembly, permission_workflow=AuthorizationWorkflow(approval_handler=handler, **workflow),
    )
    return dispatcher, ran


HELD = EgressVerdict("ask", (EgressHit("personal", "content", "面试其他公司", "f-0000000000000001"),), "private")


def test_allowed_call_runs(tmp_path):
    guard = FixedGuard(EgressVerdict.allow())
    dispatcher, ran = _dispatcher(tmp_path, guard)
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert outcome.result.ok and ran == [{"body": "x"}]
    assert guard.calls[0]["tool_name"] == "publish"


def test_held_call_without_anyone_to_ask_is_skipped(tmp_path):
    """L19: unattended runs skip the action and report why."""
    dispatcher, ran = _dispatcher(tmp_path, FixedGuard(HELD))
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert not outcome.result.ok and ran == []
    assert "No one is available" in outcome.result.err
    assert outcome.result.data["reason_code"] == "memory.egress_ask"


def test_user_can_allow_one_held_call(tmp_path):
    prompts = []

    def handler(request):
        prompts.append(request.prompt)
        return PermissionResponse("allow_once")

    dispatcher, ran = _dispatcher(tmp_path, FixedGuard(HELD), handler)
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert outcome.result.ok and ran == [{"body": "x"}]
    assert prompts[0].risk_flags == ("memory_egress",)
    assert [choice.id for choice in prompts[0].choices] == ["allow_once", "deny"]


@pytest.mark.parametrize(("hit", "code", "found"), [
    (EgressHit("personal", "content", "面试其他公司", "f-0000000000000001"), "permission.memory_egress", "“面试其他公司”"),
    (EgressHit("shared_rules", "unrequested", "AGENTS.md"), "permission.memory_shared_rules", "“AGENTS.md”"),
    (EgressHit("personal", "judge_unavailable", "TimeoutError"), "permission.memory_unchecked", ""),
])
def test_the_question_names_the_call_and_what_was_found(tmp_path, hit, code, found):
    prompts = []

    def handler(request):
        prompts.append(request.prompt)
        return PermissionResponse("deny")

    dispatcher, _ = _dispatcher(tmp_path, FixedGuard(EgressVerdict("ask", (hit,), "private")), handler)
    dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])
    prompt = prompts[0]
    assert prompt.tool_name == "publish"
    memory = prompt.to_dict()["private_memory"]
    assert memory["code"] == code and memory["params"].get("found", "") == found
    shown = present(code, memory["params"])
    assert shown.endswith(found) and shown != code
    # The terminal and editors say it too.
    assert request_rows(prompt.to_dict())[0][1] == shown  # first, where a small window does not cut it off
    assert shown in permission_text(prompt.to_dict())


REMOTE_CHANGE = ToolAccess(frozenset({"network_write"}), subject="team/app", risk_flags=("mutates_remote_state",))


@pytest.mark.parametrize("answer", ["allow_once", "deny"])
def test_a_call_that_asks_anyway_asks_once(tmp_path, answer):
    prompts = []

    def handler(request):
        prompts.append(request.prompt)
        return PermissionResponse(answer)

    dispatcher, ran = _dispatcher(tmp_path, FixedGuard(HELD), handler, access=REMOTE_CHANGE)
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert len(prompts) == 1 and prompts[0].private_memory is not None
    assert "mutates_remote_state" in prompts[0].risk_flags
    assert outcome.result.ok is (answer == "allow_once") and len(ran) == (answer == "allow_once")
    if answer == "deny":
        assert "Remove that content" in outcome.result.err
        assert outcome.result.data["reason_code"] == "memory.egress_ask"
        # The card says "Denied" by this; without it the question looks withdrawn.
        assert outcome.result.data["permission"]["decision"] == "deny"


def test_a_forbidden_call_is_refused_without_a_question(tmp_path):
    asked = []
    dispatcher, ran = _dispatcher(
        tmp_path, FixedGuard(HELD), lambda request: asked.append(request) or PermissionResponse("allow_once"),
        settings=PermissionSettings(deny=(PermissionRule("publish"),)),
    )
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert not outcome.result.ok and ran == [] and asked == []


@pytest.mark.parametrize("answer", ["allow_once", "deny"])
def test_the_auto_reviewer_does_not_answer_for_private_memory(tmp_path, answer):
    setup = Setup(tmp_path / "p", Reviewer(ALLOW), answer=answer)
    subject = PermissionSubject(
        "publish", False, lambda args: REMOTE_CHANGE, lambda args: None,
        private_memory={"code": "permission.memory_egress", "params": {"found": "“x”"}},
    )
    resolution = setup.run(subject, {"body": "x"}).resolution
    assert len(setup.questions) == 1 and setup.questions[0].private_memory is not None
    assert resolution.decision == ("allow" if answer == "allow_once" else "deny")


def test_user_denial_keeps_the_call_from_running(tmp_path):
    dispatcher, ran = _dispatcher(tmp_path, FixedGuard(HELD), lambda request: PermissionResponse("deny"))
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert not outcome.result.ok and ran == []
    assert "denied" in outcome.result.err


def test_credentials_are_refused_without_asking(tmp_path):
    asked = []
    verdict = EgressVerdict("reject", (EgressHit("secret", "credential", "ghp_…****"),), "credential")
    dispatcher, ran = _dispatcher(tmp_path, FixedGuard(verdict), lambda request: asked.append(request) or PermissionResponse("allow_once"))
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert not outcome.result.ok and ran == [] and asked == []


def test_a_crashing_guard_holds_the_call(tmp_path):
    """L18: an exception in the check must never let the call through."""
    dispatcher, ran = _dispatcher(tmp_path, FixedGuard(error=RuntimeError("boom")))
    outcome = dispatcher.execute([ToolCall("publish", {"body": "x"}, "c1")])[0]
    assert not outcome.result.ok and ran == []
