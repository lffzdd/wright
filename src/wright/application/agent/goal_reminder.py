"""What the agent is told while its session has a goal."""

from __future__ import annotations

from typing import Any

_STANDING = (
    "<system-reminder>\nThis session has a goal, given by the user:\n<goal>\n{objective}\n</goal>\n"
    "Work toward all of it, over as many turns as it takes. Do not settle for a smaller version of it. After each turn a "
    "separate check reads the conversation and decides whether the goal is reached, so before you finish, verify the result "
    "for real and let the evidence show: run the tests or commands that prove it. When nobody has to decide something, "
    "choose sensibly and go on instead of asking. When you cannot go on without the user, say plainly what you need.\n"
    "</system-reminder>"
)
_WRAP_UP = (
    "<system-reminder>\nThe token limit the user set for this goal is used up:\n<goal>\n{objective}\n</goal>\n"
    "Start nothing new. Bring what you are doing to a safe state, then say what is done, what is left and the next step."
    "\n</system-reminder>"
)


def goal_reminder(session: Any) -> str:
    """What the agent is told with each request while it works toward a goal."""
    goal = getattr(session, "goal", None)
    if goal is None or goal.status != "active":
        return ""
    text = _WRAP_UP if goal.limit_reached(session.fresh_tokens()) == "token_limit" else _STANDING
    return text.format(objective=goal.objective)


__all__ = ["goal_reminder"]
