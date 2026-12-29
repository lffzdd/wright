"""A tool result as the text that is sent: the long part as it is, after one line with the rest.

Inside JSON every line end, quote and tab of a file or of a command's output is
escaped, which costs up to a tenth more tokens and is not what the model has to
write into an edit. Codex sends such text plain as well. The conversation keeps
the JSON; only the request has the text.
"""

from __future__ import annotations

import json
from typing import Any

BELOW = "(the text after this line)"
# What has to be saved to make up for the pointer.
_LEAST_ESCAPES = 12


def result_text(content: Any) -> Any:
    """``content`` of a tool message, with its most escaped text moved out of the JSON."""
    if not isinstance(content, str) or not content.startswith("{"):
        return content
    try:
        result = json.loads(content)
    except ValueError:
        return content
    data = result.get("data")
    if "ok" not in result or not isinstance(data, dict):
        return content
    escapes = {key: len(json.dumps(value, ensure_ascii=False)) - 2 - len(value) for key, value in data.items() if isinstance(value, str)}
    key = max(escapes, key=escapes.__getitem__, default="")
    if not key or escapes[key] < _LEAST_ESCAPES:
        return content
    head = json.dumps({**result, "data": {**data, key: BELOW}}, ensure_ascii=False)
    return f"{head}\n{data[key]}"


__all__ = ["BELOW", "result_text"]
