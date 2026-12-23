"""What a failed request answers: the reason and, for a common failure, its stable code."""

from __future__ import annotations

from typing import Any

from ...common.errors import error_display


def error_detail(error: BaseException) -> str | dict[str, Any]:
    """The ``detail`` of an HTTP error. The page explains a known ``code`` in its own language."""
    code, params = error_display(error)
    if not code:
        return str(error)
    return {"message": str(error), "code": code, "params": params}


__all__ = ["error_detail"]
