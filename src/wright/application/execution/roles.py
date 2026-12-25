"""The one place that decides which of a set of tools an agent gets.

Each tool declares its roles on ``Tool.roles``; the default is root only, so a
tool missing a declaration stays with the root instead of leaking into an
isolated child or an unattended run. A user-defined subagent may narrow its
role's tools further with ``only``. Callers pass the tools the parent agent has,
so a selection can never hold more than the parent.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from copy import deepcopy
from dataclasses import replace

from ...domain.model.agent import CapabilityError
from ...domain.model.tool_definition import ExecutionRole, Tool


def tools_for_role(
    tools: Sequence[Tool], role: ExecutionRole, only: Collection[str] | None = None,
) -> list[Tool]:
    """The tools ``role`` gets, or just those named in ``only``.

    Raises ``CapabilityError`` when ``only`` names a tool the role does not get.
    """
    selected: list[Tool] = []
    for tool in tools:
        if role not in tool.roles:
            continue
        if tool.name == "shell" and role != "root":
            selected.append(_foreground_command(tool))
            continue
        selected.append(tool)
    if only is None:
        return selected
    names = {tool.name for tool in selected}
    missing = sorted(set(only) - names)
    if missing:
        raise CapabilityError(
            f"tools not available here: {', '.join(missing)}. Available: {', '.join(sorted(names))}"
        )
    return [tool for tool in selected if tool.name in only]


def _foreground_command(tool: Tool) -> Tool:
    parameters = deepcopy(tool.parameters)
    properties = parameters.get("properties", {})
    if isinstance(properties, dict):
        properties["run_in_background"] = {
            "type": "boolean",
            "const": False,
            "default": False,
            "description": "Must be false; this Agent cannot leave background processes",
        }
        # A server only makes sense in the background.
        properties.pop("ports", None)
    return replace(
        tool,
        description=(
            "Execute a foreground shell command in the shared workspace. "
            "This Agent cannot create or retain background processes."
        ),
        parameters=parameters,
    )


__all__ = [
    "ExecutionRole",
    "tools_for_role",
]
