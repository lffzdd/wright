"""``${NAME}`` and ``${NAME:-default}`` in configuration files."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand(value: Any, variables: Mapping[str, str]) -> Any:
    """Fill in all texts of a JSON value. An unknown name stays as it is."""
    if isinstance(value, str):
        return _VARIABLE.sub(lambda found: variables.get(found[1]) or (found[2] if found[2] is not None else found[0]), value)
    if isinstance(value, list):
        return [expand(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: expand(item, variables) for key, item in value.items()}
    return value


def unset_variable(text: str, variables: Mapping[str, str]) -> str:
    """The first name in ``text`` that has neither a value nor a default; empty without one."""
    return next((found[1] for found in _VARIABLE.finditer(text) if not variables.get(found[1]) and found[2] is None), "")


__all__ = ["expand", "unset_variable"]
