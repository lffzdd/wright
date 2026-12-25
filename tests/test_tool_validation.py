
import pytest

from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.application.tool_execution.validation import validate_tool_arguments
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy import PermissionResponse, ToolAccess
from wright.infrastructure.tools.command.command import (
    execute_command_tool,
)


def _schema_tool(calls, permission_calls=None):
    def describe_access(args):
        if permission_calls is not None:
            permission_calls.append(dict(args))
        return ToolAccess.internal_read()

    return Tool(
        name="structured",
        description="",
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 2},
                "mode": {"enum": ["read", "write"]},
                "items": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 1,
                },
            },
            "required": ["name", "mode"],
            "additionalProperties": False,
        },
        call=lambda args, runtime: (
            calls.append(args) or ToolResult.success(args)
        ),
        access_descriptor=describe_access,
    )


def test_invalid_arguments_fail_before_permission_and_tool(tmp_path):
    tool_calls = []
    permission_calls = []

    def approval_handler(request):
        permission_calls.append(request)
        return PermissionResponse("allow_once")

    tool = _schema_tool(tool_calls, permission_calls)
    executor = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
        permission_workflow=AuthorizationWorkflow(approval_handler=approval_handler),
    )

    outcome = executor.execute([
        ToolCall(
            "structured",
            {"name": "x", "mode": "delete", "items": [1, "two"], "extra": True},
            "c1",
        )
    ])[0]

    assert outcome.status == "failed"
    assert outcome.result.data["error"]["type"] == "tool_input_validation"
    assert len(outcome.result.data["error"]["issues"]) == 4
    assert "InputValidationError" in outcome.result.err
    assert permission_calls == []
    assert tool_calls == []


def test_missing_required_argument_returns_repairable_result(tmp_path):
    tool = _schema_tool([])
    outcome = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    ).execute([ToolCall("structured", {"name": "ok"}, "c1")])[0]

    issue = outcome.result.data["error"]["issues"][0]
    assert issue["validator"] == "required"
    assert issue["path"] == "$"
    assert "mode" in issue["message"]


def test_permission_rewritten_arguments_are_revalidated(tmp_path):
    calls = []
    tool = _schema_tool(calls)
    tool.access_descriptor = lambda args: ToolAccess(
        frozenset({"network_write"}), subject="structured"
    )
    outcome = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
        permission_workflow=AuthorizationWorkflow(
            approval_handler=lambda request: PermissionResponse(
                "allow_once", {"name": "x", "mode": "delete"}
            )
        ),
    ).execute([
        ToolCall("structured", {"name": "ok", "mode": "read"}, "c1")
    ])[0]

    assert outcome.status == "failed"
    assert outcome.result.data["permission"]["source"] == "updated_arguments_invalid"
    assert "arguments are invalid" in outcome.result.err
    assert calls == []


def test_valid_arguments_reach_permission_then_tool(tmp_path):
    calls = []
    tool = _schema_tool(calls)
    outcome = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    ).execute([
        ToolCall(
            "structured",
            {"name": "report", "mode": "read", "items": [1, 2]},
            "c1",
        )
    ])[0]

    assert outcome.status == "succeeded"
    assert calls == [{"name": "report", "mode": "read", "items": [1, 2]}]


def test_invalid_tool_schema_is_a_configuration_error(tmp_path):
    tool = Tool(
        "broken",
        "",
        {"type": "definitely-not-a-json-schema-type"},
        lambda args, runtime: ToolResult.success(),
    )
    outcome = ToolDispatchService(
        {tool.name: tool},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    ).execute([ToolCall("broken", {}, "c1")])[0]

    assert outcome.status == "failed"
    assert outcome.result.data["error"]["type"] == "tool_schema_error"
    assert "ToolSchemaError" in outcome.result.err


def _file_tool(name, required, optional=()):
    return Tool(
        name=name, description="", call=lambda args, runtime: ToolResult.success(args),
        parameters={
            "type": "object", "required": list(required),
            "properties": {key: {} for key in (*required, *optional)},
        },
    )


@pytest.mark.parametrize(("arguments", "expected"), [
    ({"command": "ls", "max_chars": 5}, "shell has no argument max_chars. It takes: command, timeout"),
    ({"file": "a.py", "start_line": 1}, "These are arguments of read; call that tool"),
    ({"file": "a.py", "content": ""}, "These are arguments of write; call that tool"),
    ({"tool_uses": [{"recipient_name": "functions.read", "parameters": {}}]}, "a tool call of its own"),
])
def test_a_call_with_the_arguments_of_another_tool_says_which(tmp_path, arguments, expected):
    tools = [
        _file_tool("shell", ["command"], ["timeout"]), _file_tool("read", ["file"], ["start_line"]),
        _file_tool("write", ["file", "content"]),
    ]
    outcome = ToolDispatchService(
        {tool.name: tool for tool in tools},
        assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    ).execute([ToolCall("shell", arguments, "c1")])[0]
    assert not outcome.result.ok and expected in outcome.result.err


def test_a_call_that_can_only_be_meant_for_another_tool_becomes_one(tmp_path):
    tools = [
        _file_tool("shell", ["command"], ["timeout"]), _file_tool("read", ["file"], ["start_line"]),
        _file_tool("write", ["file", "content"]), _file_tool("web_fetch", ["url"]), _file_tool("http_request", ["url"], ["method"]),
        _file_tool("mcp__x__open", ["path"]),
    ]
    service = ToolDispatchService(
        {tool.name: tool for tool in tools}, assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path),
    )

    def meant(name, **arguments):
        return service.intended_name(ToolCall(name, arguments, "c1"))

    assert meant("shell", file="a.py", start_line=1) == "read"
    assert meant("shell", file="a.py", content="") == "write"
    # Two tools would do, one argument is the shell's own, an MCP server's tool, a proper call, no such tool.
    assert meant("shell", url="https://example.com") == "shell"
    assert meant("shell", file="a.py", timeout=3) == "shell"
    assert meant("shell", path="a.py") == "shell"
    assert meant("read", file="a.py") == "read"
    assert meant("nothing", file="a.py") == "nothing"
    service.model_callable_names = frozenset({"shell", "write"})
    assert meant("shell", file="a.py") == "shell"


def test_an_empty_command_is_named_as_such():
    problem = validate_tool_arguments(execute_command_tool, {"command": ""})
    assert problem is not None and "command" in problem.err and "non-empty" in problem.err
