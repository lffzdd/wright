"""One answer may start every subagent of a model step; each call is still judged on its own."""

import json

import pytest

from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.service import PermissionService
from wright.application.permission.workflow import (
    ApprovalBatch,
    AuthorizationWorkflow,
)
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.core.paths import (
    project_permission_settings_path,
    user_permission_settings_path,
)
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolAccess, ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy.permission.types import PermissionResponse
from wright.infrastructure.config.permission_store import (
    FilePermissionRepository,
)


def _tool(name, started):
    return Tool(
        name=name, description="", call=lambda args, _runtime: started.append(args["task"]) or ToolResult.success("ok"),
        parameters={"type": "object", "properties": {"task": {"type": "string"}}},
        access_descriptor=lambda args: ToolAccess(frozenset({"execution_control"}), subject=args["task"]),
        is_concurrency_safe=lambda _args: True,
    )


@pytest.fixture
def run(tmp_path):
    # Subagents start without a question unless the person asks for one.
    rules = user_permission_settings_path()
    rules.parent.mkdir(parents=True, exist_ok=True)
    rules.write_text(json.dumps({"version": 2, "permissions": {"ask": ["spawn_agent", "other"]}}), encoding="utf-8")

    def execute(calls, answers):
        started, prompts = [], []
        session = Session.create("root", tmp_path)

        def ask(request):
            prompts.append(request.prompt)
            return PermissionResponse(answers[len(prompts) - 1])

        dispatch = ToolDispatchService(
            {name: _tool(name, started) for name in ("spawn_agent", "other")},
            assemble_tool_capabilities(session, None, None,
                                       permissions=PermissionService(FilePermissionRepository(tmp_path))),
            session=session, permission_workflow=AuthorizationWorkflow(approval_handler=ask),
        )
        outcomes = dispatch.execute([ToolCall(name, {"task": task}, ident) for name, task, ident in calls])
        execute.session = session
        execute.errors = [outcome.result.err for outcome in outcomes]
        return sorted(started), prompts, [outcome.result.ok for outcome in outcomes]
    return execute


def _batch(prompt):
    return next((choice for choice in prompt.choices if choice.id == "allow_once_batch"), None)


SPAWNS = [("spawn_agent", "one", "a"), ("spawn_agent", "two", "b"), ("spawn_agent", "three", "c")]


def test_one_answer_starts_the_listed_subagents_and_saves_nothing(run):
    started, prompts, _ = run(SPAWNS, ["allow_once_batch"])
    assert started == ["one", "three", "two"] and len(prompts) == 1
    assert _batch(prompts[0]).resource["tasks"] == ["one", "two", "three"]
    assert run.session.authorization.rules == ()


def test_each_one_can_still_be_answered_alone(run):
    started, prompts, ok = run(SPAWNS, ["deny", "allow_once_batch"])
    assert started == ["three", "two"] and ok == [False, True, True]
    # The denied one is not part of what the second answer covers.
    assert _batch(prompts[1]).resource["tasks"] == ["two", "three"]

    started, prompts, _ = run(SPAWNS, ["allow_once", "allow_once", "deny"])
    assert started == ["one", "two"] and _batch(prompts[2]) is None


def test_the_answer_covers_only_subagents_of_that_step(run):
    started, prompts, ok = run([*SPAWNS[:2], ("other", "sneaky", "x")], ["allow_once_batch", "deny"])
    assert started == ["one", "two"] and ok == [True, True, False]
    assert prompts[1].tool_name == "other"
    assert _batch(run(SPAWNS[:1], ["allow_once"])[1][0]) is None


def test_calls_that_share_an_id_are_asked_one_by_one(run):
    started, prompts, _ = run([("spawn_agent", "one", "a"), ("spawn_agent", "two", "a")], ["allow_once", "deny"])
    assert started == ["one"] and [_batch(prompt) for prompt in prompts] == [None, None]


def test_a_deny_rule_still_stops_one_of_them(run, tmp_path):
    path = project_permission_settings_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 2, "permissions": {"deny": ["spawn_agent(two)"]}}), encoding="utf-8")
    started, prompts, ok = run(SPAWNS, ["allow_once_batch"])
    assert started == ["one", "three"] and ok == [True, False, True] and len(prompts) == 1
    assert "deny rule" in run.errors[1]


def test_the_answer_does_not_cover_changed_arguments():
    first, second = (ToolCall("spawn_agent", {"task": task}, task) for task in ("one", "two"))
    batch = ApprovalBatch(((first, "one"), (second, "two")))
    batch.allow_following(first)
    assert batch.allows(second) and not batch.allows(first)
    second.arguments["task"] = "something else"
    assert not batch.allows(second)
