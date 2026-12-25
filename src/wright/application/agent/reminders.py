"""Where a request's reminders go: each stays where it first appeared.

Reminders are not part of the transcript, but providers cache a request by its
beginning. One that moved to the end of every request would make each step pay
for the whole turn again, so a reminder is placed after the newest message once
and later requests only add to what was sent before.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from ...domain.model.session import USER_AUTHORED_SOURCES, MessageRecord
from ...domain.model.tool_names import called_tool
from ...utils.token_counter import estimate_tokens

# The model's own plan updates are in the conversation. After this many replies without one, it is told again.
PLAN_QUIET_STEPS = 10
# A standing reminder is repeated after each user message, where it counts most. Copies of
# up to this many tokens stay behind; a longer one moves, which costs the cache once a turn.
_KEPT_COPY_TOKENS = 300


@dataclass(frozen=True)
class PlacedReminder:
    """``text`` as a user message after the record ``after`` (empty: at the end)."""

    after: str
    text: str
    # A note about the plan as it was then. It is not withdrawn when the plan moves on.
    plan: bool = False


def place_reminders(
    placed: Sequence[PlacedReminder],
    records: Sequence[MessageRecord],
    standing: Sequence[str],
    *,
    plan: str = "",
    plan_carried: bool = False,
) -> tuple[PlacedReminder, ...]:
    """The reminders of the next request, given those of the last one.

    ``records`` are the messages the request is built from. ``standing`` texts
    hold now: one that changed or no longer holds is taken out of the request.
    ``plan`` describes the current plan, empty without one.
    """
    positions = {record.id: index for index, record in enumerate(records)}
    # A rewind reuses ids: never come between a tool call and its result.
    inside = {
        records[index - 1].id for index in range(1, len(records)) if records[index].message.get("role") == "tool"
    }
    kept = [
        note for note in placed
        if note.after in positions and note.after not in inside and (bool(plan) if note.plan else note.text in standing)
    ]
    tail = records[-1].id if records else ""
    newest_user = max((index for index, record in enumerate(records) if record.source in USER_AUTHORED_SOURCES), default=0)

    if plan:
        told = max(
            [_newest_plan_update(records), *(positions[note.after] for note in kept if note.plan)],
        )
        quiet = sum(record.message.get("role") == "assistant" for record in records[told + 1:])
        if told < 0 or (plan_carried and told < newest_user) or quiet >= PLAN_QUIET_STEPS:
            kept.append(PlacedReminder(tail, plan, plan=True))
    for text in dict.fromkeys(standing):
        copies = [note for note in kept if not note.plan and note.text == text]
        if any(positions[note.after] >= newest_user for note in copies):
            continue
        if copies and estimate_tokens(text) > _KEPT_COPY_TOKENS:
            kept = [note for note in kept if note not in copies]
        kept.append(PlacedReminder(tail, text))
    return tuple(kept)


def _newest_plan_update(records: Sequence[MessageRecord]) -> int:
    for index in range(len(records) - 1, -1, -1):
        for call in records[index].message.get("tool_calls") or ():
            function = call.get("function") or {}
            name, raw = str(function.get("name") or ""), str(function.get("arguments") or "")
            if name == "update_plan" or ("update_plan" in raw and _called_through(name, raw) == "update_plan"):
                return index
    return -1


def _called_through(name: str, raw: str) -> str:
    try:
        arguments = json.loads(raw)
    except ValueError:
        return name
    return called_tool(name, arguments)[0] if isinstance(arguments, dict) else name


__all__ = ["PLAN_QUIET_STEPS", "PlacedReminder", "place_reminders"]
