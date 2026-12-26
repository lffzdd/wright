"""Tool argument validation at the execution boundary.

The model-visible ``Tool.parameters`` value is JSON Schema.  Advertising that
schema without enforcing it leaves permission checks and tool functions to
receive malformed values.  This module turns schema failures into ordinary,
structured tool results so the model can repair its next call.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ...core.lazy_import import lazy_module
from ...domain.model.mcp import MCP_TOOL_PREFIX
from ...domain.model.tool import ToolResult
from ...domain.model.tool_definition import Tool

if TYPE_CHECKING:
    from jsonschema import SchemaError, ValidationError

# Loaded by the first tool call.
jsonschema = lazy_module("jsonschema")
referencing = lazy_module("referencing")

# Keywords that run a regular expression of the schema, here or inside the library.
_REGEX_KEYWORDS = frozenset({"pattern", "patternProperties", "unevaluatedProperties", "unevaluatedItems"})
# Keywords that can fail because a schema inside them passed.
_REVERSING_KEYWORDS = frozenset({"not", "oneOf", "if", "contains", "disallow"})
# A second or two of work. Nested references can multiply a small schema without end.
_MAX_SERVER_STEPS = 50_000


def validate_tool_arguments(tool: Tool, arguments: dict[str, Any]) -> ToolResult | None:
    """Return ``None`` when valid, otherwise a structured failed result.

    Schema validation deliberately happens before permission resolution: an
    invalid call must neither prompt the user nor reach tool-specific policy.

    The schema of an MCP tool comes from its server, which checks the arguments
    itself. What could take for ever to decide here is left to the server.
    """
    schema = tool.parameters
    try:
        validator_cls = jsonschema.validators.validator_for(schema)
        if tool.name.startswith(MCP_TOOL_PREFIX):
            # Without the format checker, which would compile every pattern.
            validator_cls.check_schema(schema, format_checker=None)
            if _changes_dialect(schema):
                return None
            validator_cls = _bounded(validator_cls)
            # Naming its dialect again would bring the library's own keywords back.
            schema = {key: value for key, value in schema.items() if key != "$schema"}
        else:
            validator_cls.check_schema(schema)
        errors = sorted(
            # An explicit registry: without one, a $ref to a URL would be fetched
            # here, before any permission check.
            validator_cls(schema, registry=referencing.Registry()).iter_errors(arguments),
            key=_error_sort_key,
        )
    except _LeftToServer:
        return None
    except jsonschema.SchemaError as exc:
        return _configuration_error(tool, exc)
    except Exception as exc:
        # Invalid/unresolvable references and custom schema failures are tool
        # configuration errors, not model input mistakes.
        return ToolResult.fail(
            f"ToolSchemaError: {tool.name} parameter schema cannot be used: {exc}",
            data={
                "error": {
                    "type": "tool_schema_error",
                    "tool": tool.name,
                    "message": str(exc),
                }
            },
        )

    if not errors:
        return None

    details = [_validation_detail(error) for error in errors]
    first = details[0]
    location = first["path"] or "$"
    return ToolResult.fail(
        f"InputValidationError: {tool.name} argument {location} {first['message']}",
        data={
            "error": {
                "type": "tool_input_validation",
                "tool": tool.name,
                "issues": details,
            }
        },
        code="error.tool_arguments", params={"tool": tool.name, "detail": f"{location} {first['message']}"},
    )


def validate_model_call(tool: Tool, arguments: dict[str, Any]) -> ToolResult | None:
    """Check a call as the model wrote it.

    An argument that one of Wright's own tools does not have is refused with the
    names it has: ignoring it could drop what the model relied on. Wright and hooks
    may add arguments of their own later, such as the answer to ``ask_user``.
    """
    failed = validate_tool_arguments(tool, arguments)
    if failed is not None:
        return failed
    known = tool.parameters.get("properties")
    if tool.name.startswith(MCP_TOOL_PREFIX) or not known or tool.parameters.get("additionalProperties"):
        return None
    unknown = [name for name in arguments if name not in known]
    if not unknown:
        return None
    return ToolResult.fail(
        f"InputValidationError: {tool.name} has no argument {', '.join(unknown)}. It takes: {', '.join(known)}",
        data={"error": {"type": "tool_input_validation", "tool": tool.name, "unknown": unknown}},
        code="error.tool_arguments", params={"tool": tool.name, "detail": f"unknown argument {', '.join(unknown)}"},
    )


def intended_tool(named: Tool, arguments: dict[str, Any], tools: Iterable[Tool]) -> Tool | None:
    """The one tool these arguments are for, when they cannot be meant for ``named``.

    Models sometimes put the arguments of one tool under the name of another, such as
    ``shell`` with nothing but a file and its content. The tools of MCP servers are left
    out on both sides: Wright does not know what their arguments mean.
    """
    if not arguments or named.name.startswith(MCP_TOOL_PREFIX) or set(arguments) & set(named.parameters.get("properties") or ()):
        return None
    if validate_model_call(named, arguments) is None:
        return None
    fitting = [
        tool for tool in tools
        if tool is not named and not tool.name.startswith(MCP_TOOL_PREFIX) and validate_model_call(tool, arguments) is None
        and set(arguments) <= set(tool.parameters.get("properties") or ())
    ]
    return fitting[0] if len(fitting) == 1 else None


def with_intended_tool(result: ToolResult, arguments: dict[str, Any], tools: Iterable[Tool]) -> ToolResult:
    """Add to a failed validation which call was probably meant, when the arguments show it.

    ``intended_tool`` settled the clear cases before; here several tools would fit, or
    the model wrapped several calls in one.
    """
    if isinstance(arguments.get("tool_uses"), list):
        hint = "Calls are not wrapped: make each of these a tool call of its own, all in the same reply"
    else:
        fitting = [
            tool.name for tool in tools
            if arguments and set(tool.parameters.get("required") or ()) <= set(arguments) <= set(tool.parameters.get("properties") or ())
        ]
        if not 0 < len(fitting) <= 3:
            return result
        hint = f"These are arguments of {' or '.join(fitting)}; call that tool if you meant it"
    return replace(result, err=f"{result.err}. {hint}.")


def schema_problem(schema: Any) -> str:
    """Why ``schema`` cannot describe the arguments of a tool, or an empty string."""
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return 'its top level must have "type": "object"'
    try:
        jsonschema.validators.validator_for(schema).check_schema(schema)
    except jsonschema.SchemaError as exc:
        return f"{_json_path(exc.absolute_path)} {exc.message}"
    pending: list[Any] = [schema]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            target = item.get("$ref")
            if isinstance(target, str) and not target.startswith("#"):
                return f"it refers to another document: {target}"
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return ""


class _LeftToServer(Exception):
    """Checking took too many steps."""


def _bounded(validator_cls: Any) -> Any:
    """The validator without regular expressions and with a limit on its steps, for one check.

    Python cannot stop a regular expression, so none of the schema's is run or
    compiled. A keyword that needs one passes; where that could turn into an
    error, as in ``not``, the enclosing keyword passes as well. An error that is
    reported is therefore always a real one.
    """
    steps = 0
    undecided = False

    def bounded(name: str, original: Any) -> Any:
        def keyword(validator: Any, value: Any, instance: Any, schema: Any) -> list[ValidationError]:
            nonlocal steps, undecided
            steps += 1
            if steps > _MAX_SERVER_STEPS:
                raise _LeftToServer
            if name in _REGEX_KEYWORDS or (name == "additionalProperties" and "patternProperties" in schema):
                undecided = True
                return []
            before, undecided = undecided, False
            errors = list(original(validator, value, instance, schema) or ())
            if undecided and name in _REVERSING_KEYWORDS:
                errors = []
            undecided = undecided or before
            return errors

        return keyword

    return jsonschema.validators.extend(
        validator_cls, {name: bounded(name, original) for name, original in validator_cls.VALIDATORS.items()},
    )


def _changes_dialect(schema: dict[str, Any]) -> bool:
    """Whether a part of the schema names a dialect; the library would then switch to its own validator."""
    pending: list[Any] = list(schema.values())
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            if isinstance(item.get("$schema"), str):
                return True
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def _configuration_error(tool: Tool, error: SchemaError) -> ToolResult:
    detail = _validation_detail(error)
    return ToolResult.fail(
        f"ToolSchemaError: {tool.name} parameter schema is invalid: {detail['message']}",
        data={
            "error": {
                "type": "tool_schema_error",
                "tool": tool.name,
                "issues": [detail],
            }
        },
    )


def _validation_detail(error: ValidationError | SchemaError) -> dict[str, Any]:
    return {
        "path": _json_path(error.absolute_path),
        "schema_path": _json_path(error.absolute_schema_path),
        "validator": error.validator,
        "message": error.message,
    }


def _json_path(parts) -> str:
    path = "$"
    for part in parts:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            escaped = str(part).replace("~", "~0").replace("/", "~1")
            path += f"/{escaped}"
    return path


def _error_sort_key(error: ValidationError) -> tuple[str, str]:
    return (_json_path(error.absolute_path), error.message)
