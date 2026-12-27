"""What a session keeps working toward over several turns, until it is reached or cannot go on."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Literal
from uuid import uuid4

from ....common.errors import coded

# active: turns follow one another. waiting: goes on by itself at ``resume_at``.
# paused and blocked: somebody has to say so. done: nothing left to do.
GoalStatus = Literal["active", "waiting", "paused", "blocked", "done"]
GOAL_STATUSES = frozenset({"active", "waiting", "paused", "blocked", "done"})
MAX_OBJECTIVE_CHARS = 4_000
# Pauses that a message of the user ends: they went on with the work, and nobody asked for the pause.
_ENDED_BY_A_MESSAGE = frozenset({"restarted", "error", "usage_limit", "no_progress"})
_OPTION = re.compile(r"--(turns|tokens)(?:=|\s+)(\S+)\s*")
_AMOUNT = re.compile(r"(\d+(?:\.\d+)?)([km]?)", re.IGNORECASE)
_ACTIONS = {
    "pause": "pause", "resume": "resume", "clear": "clear",
    "stop": "clear", "off": "clear", "cancel": "clear", "none": "clear", "reset": "clear",
}


class GoalError(ValueError):
    """The goal cannot be set or changed like that."""


@dataclass
class Goal:
    objective: str
    id: str = field(default_factory=lambda: uuid4().hex[:8])
    status: GoalStatus = "active"
    # Why it stands as it does: a short name that interfaces explain, and words of the check or the provider.
    code: str = ""
    reason: str = ""
    # What the last check still found missing, for the next turn.
    missing: str = ""
    created_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    resume_at: float | None = None
    max_turns: int | None = None
    max_tokens: int | None = None
    turns: int = 0
    tokens: int = 0
    seconds: float = 0.0
    # Where the limits count from. Going on after a limit allows the same amount again.
    turns_from: int = 0
    tokens_from: int = 0
    # Turns in a row that used no tool, and failed attempts in a row.
    idle_turns: int = 0
    retries: int = 0
    # The first message of the goal, the usage already counted, and the runs already counted and judged.
    first_message: int = 0
    usage_mark: int = 0
    counted_run: str = ""
    judged_run: str = ""

    @property
    def going(self) -> bool:
        """Whether it starts turns by itself, now or later."""
        return self.status in {"active", "waiting"}

    def count(self, run_id: str, usage: int, seconds: float, *, used_tools: bool) -> None:
        """Add a finished turn, once."""
        if run_id == self.counted_run:
            return
        self.counted_run = run_id
        self.turns += 1
        self.seconds += max(0.0, seconds)
        self.idle_turns = 0 if used_tools else self.idle_turns + 1
        self.count_usage(usage)

    def count_usage(self, usage: int) -> None:
        self.tokens += max(0, usage - self.usage_mark)
        self.usage_mark = usage

    def limit_reached(self, usage: int | None = None) -> str:
        """Which limit is used up, or "". ``usage`` includes the turn that still runs."""
        tokens = self.tokens + (max(0, usage - self.usage_mark) if usage is not None else 0)
        if self.max_tokens is not None and tokens - self.tokens_from >= self.max_tokens:
            return "token_limit"
        if self.max_turns is not None and self.turns - self.turns_from >= self.max_turns:
            return "turn_limit"
        return ""

    def hold(self, status: GoalStatus, code: str, reason: str = "", *, resume_at: float | None = None) -> None:
        self.status, self.code, self.reason, self.resume_at = status, code, reason[:2_000], resume_at
        self.ended_at = time.time() if status == "done" else None

    def go_on(self, usage: int, run_id: str) -> None:
        """Start again from here, with the full limits and none of the earlier failures."""
        self.status, self.code, self.reason, self.resume_at, self.ended_at = "active", "", self.missing, None, None
        self.turns_from, self.tokens_from = self.turns, self.tokens
        self.idle_turns = self.retries = 0
        self.usage_mark = usage
        self.counted_run = self.judged_run = run_id

    def ends_with_a_message(self) -> bool:
        """Whether a message of the user puts it to work again."""
        return self.status in {"blocked", "waiting"} or (self.status == "paused" and self.code in _ENDED_BY_A_MESSAGE)

    def settle(self) -> None:
        """The process that worked on it is gone. Opening a session does not start work by itself."""
        if self.status == "active":
            self.hold("paused", "restarted", self.reason)

    def view(self) -> dict[str, Any]:
        """For interfaces."""
        return {name: getattr(self, name) for name in (
            "id", "objective", "status", "code", "reason", "created_at", "ended_at", "resume_at",
            "max_turns", "max_tokens", "turns", "tokens", "seconds",
        )}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: Any) -> Goal | None:
        """What was saved, or None when it cannot be read: a goal must not keep a session from opening."""
        if not isinstance(value, dict) or not str(value.get("objective") or "").strip():
            return None
        if value.get("status") not in GOAL_STATUSES:
            return None
        known = {item.name for item in fields(cls)}
        goal = cls(**{name: item for name, item in value.items() if name in known})
        numbers = (goal.turns, goal.tokens, goal.turns_from, goal.tokens_from, goal.usage_mark, goal.first_message)
        return goal if all(isinstance(item, int) for item in numbers) else None


def parse_goal_command(text: str) -> tuple[str, dict[str, Any]]:
    """``/goal ...`` as ``show``, ``pause``, ``resume``, ``clear`` or ``set`` with what to set."""
    rest = text.strip().partition(" ")[2].strip()
    if not rest:
        return "show", {}
    if rest.lower() in _ACTIONS:
        return _ACTIONS[rest.lower()], {}
    limits: dict[str, Any] = {}
    while found := _OPTION.match(rest):
        name = "max_turns" if found[1] == "turns" else "max_tokens"
        limits[name] = _amount(found[2], whole=name == "max_turns")
        rest = rest[found.end():]
    if rest in {"--turns", "--tokens"}:
        raise coded(GoalError("a limit needs a number"), "notice.goal.usage")
    return "set", {"objective": check_objective(rest), **limits}


def check_objective(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise coded(GoalError("say what the goal is"), "notice.goal.usage")
    if len(cleaned) > MAX_OBJECTIVE_CHARS:
        raise coded(
            GoalError(f"a goal can have at most {MAX_OBJECTIVE_CHARS} characters"),
            "notice.goal.too_long", count=MAX_OBJECTIVE_CHARS,
        )
    return cleaned


def _amount(text: str, *, whole: bool) -> int:
    """``200k`` as 200000. Turns take no unit."""
    found = _AMOUNT.fullmatch(text)
    value = 0
    if found and not (whole and (found[2] or "." in found[1])):
        value = int(float(found[1]) * {"": 1, "k": 1_000, "m": 1_000_000}[found[2].lower()])
    if value < 1:
        raise coded(GoalError(f"not a usable limit: {text}"), "notice.goal.bad_limit", given=text)
    return value


__all__ = ["GOAL_STATUSES", "MAX_OBJECTIVE_CHARS", "Goal", "GoalError", "GoalStatus", "check_objective", "parse_goal_command"]
