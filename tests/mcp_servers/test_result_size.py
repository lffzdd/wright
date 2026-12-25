"""The model reads every field of a result, so nothing is in it twice."""

import json

import pytest
from mcp import types

from wright.infrastructure.tools.mcp_result import to_tool_result

ROWS = {"rows": [{"name": "heron", "count": 3}]}


def _seen(text, **fields):
    result = types.CallToolResult(content=[types.TextContent(type="text", text=text)], **fields)
    return json.dumps(to_tool_result(result).to_model_dict())


@pytest.mark.parametrize("failed", [False, True])
def test_text_is_sent_once(failed):
    assert _seen("the only heron", isError=failed).count("the only heron") == 1


@pytest.mark.parametrize("text, structured", [
    (json.dumps(ROWS), ROWS), (json.dumps(ROWS, indent=2), ROWS), ("3 herons", {"result": "3 herons"}),
])
def test_structured_content_that_repeats_the_text_is_left_out(text, structured):
    assert _seen(text, structuredContent=structured).count("heron") == 1


def test_structured_content_that_says_more_is_kept():
    assert "heron" in _seen("1 row", structuredContent=ROWS)
