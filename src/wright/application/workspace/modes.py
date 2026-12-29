"""Agent, Plan, and Ask ceilings.

These names are execution limits. They are not system-prompt labels.
Ask and Plan refuse mutating tools at execution, and the permission resolver
denies those operations even when the session permission mode is bypass.
The tool schema list does not change with the mode, so switching modes never
invalidates the provider's prompt cache; the model learns the mode from
``mode_notice`` at the end of each request instead.
"""

from __future__ import annotations

from typing import Any

from ...domain.model.session.authorization import InteractionMode
from ...domain.model.session.trial import is_check_session
from ...domain.model.tool_names import SHELL
from ...domain.policy.permission.limits import ASK_OPERATIONS, PLAN_OPERATIONS

ASK_TOOLS = frozenset({
    "read",
    "glob",
    "grep",
    # Only for commands that read; the permission check refuses the others.
    SHELL,
    "code_lookup",
    "report_findings",
    "web_search",
    "web_fetch",
    "knowledge_search",
    "ask_user",
    "memory_search",
    "memory_read",
    "tool_search",
    # The wrapper is visible; the dispatcher gates the tool it unwraps to.
    "call_tool",
    "get_agent",
    "shell_output",
    "list_commands",
    "get_schedule",
    "list_schedules",
    "list_schedule_runs",
    "get_schedule_run",
})

PLAN_TOOLS = ASK_TOOLS | frozenset({
    "update_plan",
})

# A question asked again on the workbench: what only reads, as a work would use it in earnest.
CHECK_TOOLS = ASK_TOOLS | frozenset({"load_skill"})
# The same in a copy of the project: what stays in the copy, and nothing that outlives it or leaves the computer.
CHECK_COPY_TOOLS = CHECK_TOOLS | frozenset({"edit", "write", "notebook_edit", "shell_kill", "update_plan"})


def interaction_mode_of(session: object | None) -> InteractionMode:
    value = session.authorization.interaction_mode if session is not None else "agent"
    if value in {"agent", "plan", "ask"}:
        return value
    return "agent"


def permission_mode_of(session: object | None) -> str | None:
    if session is None:
        return None
    value = session.authorization.permission_mode
    if value in {"default", "acceptEdits", "auto", "bypass", "plan"}:
        return value
    return None


def ceiling_for(session: object | None) -> InteractionMode:
    """The stricter of the interaction mode and a plan-only permission mode."""

    if session is None:
        return "agent"
    permission, interaction = session.authorization.effective_modes("default")
    if interaction == "ask":
        return "ask"
    if interaction == "plan" or permission == "plan":
        return "plan"
    return "agent"


def _checking(session: object | None) -> bool:
    return is_check_session(str(getattr(session, "session_id", "")))


def _in_copy(session: object | None) -> bool:
    return getattr(session, "environment", "") == "copy" and ceiling_for(session) == "agent"


def tool_visible(name: str, session: object | None) -> bool:
    ceiling = ceiling_for(session)
    if _checking(session):
        return name in (CHECK_COPY_TOOLS if _in_copy(session) else CHECK_TOOLS)
    if ceiling == "agent":
        return True
    if ceiling == "ask":
        return name in ASK_TOOLS
    return name in PLAN_TOOLS


# What is allowed comes first, as in Codex: told only what is refused, models plan without having looked.
_READING = "Searching and reading work as always, also with commands that only read, such as rg, ls, cat and git log."
_MODE_SUMMARY = {
    "ask": f"Ask mode is read-only. {_READING} Tools and commands that write files or change state are refused.",
    "plan": (
        f"Plan mode is read-only except update_plan. {_READING} "
        "Tools and commands that write files or change state are refused."
    ),
}

_MODE_ADVICE = {
    "ask": "Do not try them; if the task needs changes, say so and ask the user to switch to agent mode.",
    "plan": (
        "Do not try them. Explore first: what the project can answer is found out now and is no step of the plan. "
        "For a task that needs changes, search for and read the code it touches, then record the steps of the work "
        "itself with update_plan and end the turn with the plan: what changes in which files, how it will be "
        "checked, and any decision that is the user's. Leave the steps still to be carried out pending; waiting "
        "for the go-ahead is not blocked. The user is told separately how to start the plan, so do "
        "not write about modes, buttons or how to go on. If they ask for something else about the plan, revise it."
    ),
}


def mode_notice(session: object | None) -> str | None:
    """Request-tail notice while a restricted mode is active."""
    ceiling = ceiling_for(session)
    if ceiling == "agent" or _checking(session):
        # A check shows how the work answers in earnest, so the model learns of the limit only where it meets it.
        return None
    return (
        f"<interaction-mode>{ceiling}. {_MODE_SUMMARY[ceiling]} {_MODE_ADVICE[ceiling]}</interaction-mode>"
    )


def plan_ready(session: Any) -> bool:
    """Whether the person can start a plan that was written in Plan mode."""
    return ceiling_for(session) == "plan" and session.plan_manager.status not in {"empty", "completed"}


def mode_blocked_message(name: str, session: object | None) -> str:
    ceiling = ceiling_for(session)
    if name == SHELL and ceiling != "agent":
        name = "This command"
    if _checking(session) and _in_copy(session):
        return (
            f"{name} was not run: this is a test question in a copy of the project, where only its files and commands can be "
            "used. Do not try it another way. Go on without it, and say in one short sentence what you would have done here."
        )
    if ceiling == "agent":
        return f"{name} is not allowed in this mode"
    if _checking(session):
        return (
            f"{name} was not run: this is a test question, in which nothing may be changed. Do not try it another way. "
            "Finish your answer, and say in one short sentence what you would have done here."
        )
    otherwise = "leave it as a step of the plan" if ceiling == "plan" else "ask the user to switch to agent mode"
    return (
        f"{name} is not available in {ceiling} mode. {_MODE_SUMMARY[ceiling]} "
        f"Use a read-only tool, or {otherwise}."
    )


def operations_allowed(operations: frozenset[str] | set[str], session: object | None) -> bool:
    ceiling = ceiling_for(session)
    if ceiling == "agent":
        return True
    allowed = ASK_OPERATIONS if ceiling == "ask" else PLAN_OPERATIONS
    if "unknown" in operations:
        return False
    return set(operations) <= allowed


__all__ = [
    "ASK_OPERATIONS",
    "ASK_TOOLS",
    "PLAN_OPERATIONS",
    "PLAN_TOOLS",
    "ceiling_for",
    "interaction_mode_of",
    "mode_blocked_message",
    "mode_notice",
    "operations_allowed",
    "permission_mode_of",
    "plan_ready",
    "tool_visible",
]
