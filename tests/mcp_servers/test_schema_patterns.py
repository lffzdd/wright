"""A server's schema cannot hang the check of its arguments: its patterns are never run, its steps are counted."""

import re
import time

import pytest

from wright.application.tool_execution.validation import validate_tool_arguments
from wright.domain.model.tool import ToolResult
from wright.domain.model.tool_definition import Tool
from wright.infrastructure.tools.mcp_client import usable_schema

SLOW = "^(a+)+$"  # doubles its time with every further "a"
TEXT = "a" * 60 + "!"


def _check(schema, value, name="mcp__s__t"):
    tool = Tool(name=name, description="", parameters=usable_schema(schema), call=lambda args, runtime: ToolResult.success())
    assert tool.parameters == schema  # the model sees what the server said
    return validate_tool_arguments(tool, value)


def _object(**properties):
    return {"type": "object", "properties": properties}


@pytest.fixture(autouse=True)
def no_slow_pattern_runs(monkeypatch):
    """Running one would hang the test, so it fails instead."""
    original = re.search

    def search(pattern, *rest, **options):
        assert "a+" not in str(pattern), "the server's pattern was run"
        return original(pattern, *rest, **options)

    monkeypatch.setattr(re, "search", search)


@pytest.mark.parametrize("schema", [
    _object(x={"type": "string", "pattern": SLOW}),
    {**_object(x={"pattern": SLOW}), "$schema": "https://json-schema.org/draft/2020-12/schema"},
    {**_object(x={"pattern": SLOW}), "$schema": "http://json-schema.org/draft-07/schema#"},
    _object(x={"$schema": "http://json-schema.org/draft-07/schema#", "pattern": SLOW}),
    {**_object(x={"$ref": "#/$defs/slow"}), "$defs": {"slow": {"pattern": SLOW}}},
    {"type": "object", "patternProperties": {SLOW: {"type": "string"}}, "additionalProperties": False},
    {"type": "object", "patternProperties": {SLOW: {}}, "unevaluatedProperties": False},
    {"type": "object", "propertyNames": {"pattern": SLOW}},
    _object(x={"not": {"pattern": SLOW}}),
    _object(x={"not": {"not": {"pattern": SLOW}}}),
    _object(x={"oneOf": [{"pattern": SLOW}, {"type": "string"}]}),
    _object(x={"if": {"pattern": SLOW}, "then": {"type": "integer"}, "else": {"type": "integer"}}),
    {"$schema": "http://json-schema.org/draft-03/schema#", **_object(x={"disallow": [{"pattern": SLOW}]})},
    _object(x={"pattern": r"\p{L}+(?<year>\d{4})"}),  # JavaScript syntax that Python cannot read
])
def test_what_only_a_pattern_could_decide_is_left_to_the_server(schema):
    started = time.monotonic()
    assert _check(schema, {"x": TEXT, TEXT: "v"}) is None
    assert time.monotonic() - started < 2


def test_everything_else_in_the_schema_is_still_checked():
    schema = {
        "type": "object", "required": ["day"], "additionalProperties": False,
        "properties": {
            "day": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$", "maxLength": 10},
            "pattern": {"type": "string"},  # a parameter of that name, not the keyword
            "size": {"oneOf": [{"type": "integer"}, {"type": "number", "minimum": 5}]},
            "kind": {"anyOf": [{"type": "integer"}, {"type": "string", "pattern": SLOW}]},
            "list": {"type": "array", "contains": {"type": "string"}},
        },
    }
    good = {"day": "2026-01-02", "pattern": "x", "size": 3, "kind": TEXT, "list": ["a"]}
    assert _check(schema, good) is None
    for wrong, words in (
        ({"day": 3}, "is not of type 'string'"), ({"day": "2026-01-02T00:00"}, "too long"), ({}, "'day' is a required property"),
        ({**good, "other": 1}, "'other' was unexpected"), ({**good, "pattern": 3}, "is not of type"), ({**good, "size": 7}, "valid under each"),
        ({**good, "kind": []}, "not valid under any"), ({**good, "list": [1]}, "does not contain"),
    ):
        assert words in _check(schema, wrong).err


def test_a_real_error_beside_an_undecided_not_is_reported():
    schema = _object(x={"allOf": [{"not": {"pattern": SLOW}}, {"not": {"type": "string"}}]})
    assert "should not be valid" in _check(schema, {"x": TEXT}).err


def test_wrights_own_patterns_still_count():
    assert not _check(_object(x={"type": "string", "pattern": "^b$"}), {"x": "c"}, name="built_in").ok


def test_compiling_a_huge_pattern_is_avoided_as_well(monkeypatch):
    def compile_pattern(pattern, *_args):
        raise AssertionError(f"compiled {str(pattern)[:20]}")

    monkeypatch.setattr(re, "compile", compile_pattern)
    assert _check(_object(x={"pattern": "(?i)" + "[\x00-\uffff]" * 1_000}), {"x": "y"}) is None


def test_references_that_multiply_are_given_up():
    """Forty lines of schema that take 2^40 steps, without any pattern."""
    parts = {f"d{number}": {"allOf": [{"$ref": f"#/$defs/d{number - 1}"}] * 2} for number in range(1, 41)}
    schema = {**_object(x={"$ref": "#/$defs/d40"}), "$defs": {"d0": {"type": "string"}, **parts}}
    started = time.monotonic()
    assert _check(schema, {"x": "a"}) is None
    assert time.monotonic() - started < 20
