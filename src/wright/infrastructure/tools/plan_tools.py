"""Expose the session PlanManager as model-callable tools."""

from __future__ import annotations

from ...domain.feedback import system_text
from ...domain.model.planning.plan import PlanError
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import ALL_ROLES, Tool
from ...domain.model.tool_names import UPDATE_PLAN
from ...domain.model.tool_runtime import ToolRuntime
from .system_result import fail_text


def _plan_failure(exc: Exception, manager=None) -> ToolResult:
    if isinstance(exc, PlanError) and exc.code:
        result = fail_text(system_text(exc.code, str(exc), **exc.params))
        if manager is not None:
            # A rule rejection leaves the plan as it was; show that plan and
            # which rule refused the change, so the card is not just the error.
            result.display = {
                **_plan_view(manager.snapshot()),
                "rejected": {"code": exc.code, "params": dict(exc.params)},
            }
        return result
    return ToolResult.fail(str(exc))


def _describe_plan_update(arguments: dict) -> ToolAccess:
    del arguments
    return ToolAccess(frozenset({"plan_update"}), subject="", reason="update the current session plan")


def _manager(runtime: ToolRuntime | None):
    manager = runtime.capabilities.plan_manager if runtime and runtime.capabilities else None
    if manager is None:
        raise RuntimeError("plan tool requires a Session with PlanManager")
    return manager


def _plan_view(plan: dict) -> dict:
    """The plan as the transcript card shows it; the model gets only the acknowledgement."""
    return {
        "objective": plan.get("objective", ""),
        "steps": [
            {key: step.get(key, "") for key in ("id", "title", "status", "note")}
            for step in plan["steps"]
        ],
    }


def update_plan(steps: list[dict], runtime: ToolRuntime | None = None) -> ToolResult:
    manager = None
    try:
        manager = _manager(runtime)
        plan = manager.apply_steps(steps)
    except Exception as e:
        return _plan_failure(e, manager)
    # Short: the model wrote the plan itself.
    done = sum(step["status"] == "completed" for step in plan["steps"])
    return ToolResult.success(f"Plan updated: {done}/{len(plan['steps'])} done.", display=_plan_view(plan))


update_plan_tool = Tool(
    name=UPDATE_PLAN,
    roles=ALL_ROLES,
    # Its first sentence is all a model sees of it until it is loaded.
    description=(
        "Show the user a checklist of the steps, when they ask for a plan or the work is long with several separate parts. "
        "Send the whole list each time: it replaces the one before, so leave out a step that is no longer needed. "
        "Mark a step in_progress when you start it and completed as soon as it is done. "
        "blocked is for a step that waits for the user or something outside your control."
    ),
    parameters={
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "blocked"]},
                    },
                    "required": ["title", "status"],
                },
            },
        },
        "required": ["steps"],
    },
    call=lambda args, runtime: update_plan(**args, runtime=runtime),
    access_descriptor=_describe_plan_update,
    required_capabilities=frozenset({"plan"}),
    # Models follow long work without a list. Plan mode has it at hand (``SessionTools``).
    defer_to_model=True,
)


plan_tools: list[Tool] = [update_plan_tool]
