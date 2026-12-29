"""What an agent can do changes during a conversation: where the next request says so.

Providers cache a request by its beginning, which is the tool list and the system prompt. So both
stay as the conversation began with them, and what is new follows the newest message, once, and
keeps that place. The project's instructions and the like are brought up to date where they stand:
an old version must not stay in the request.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from ...domain.model.llm.tool_changes import tools_after
from ...domain.model.session import COMPACT_SUMMARY_SOURCE, MessageRecord
from ...domain.model.tool_names import SUGGEST_BLOCKS
from ...domain.prompt import (
    MORE_TOOLS,
    PLAIN_PARTS,
    TOOL_LIST_LINE,
    system_prompt_parts,
)

# These lists can grow by lines: the environment names what is installed only for an agent that runs commands.
_LISTS = frozenset({"Environment", MORE_TOOLS})


@dataclass(frozen=True)
class ToolChange:
    """``message`` after the record ``after``. The rest is what holds from there on."""

    after: str
    message: dict[str, Any]
    guidance: frozenset[str] = frozenset()
    sections: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ConversationTools:
    """The start of a conversation's requests, and the changes since."""

    key: tuple[str, ...]
    tools: tuple[dict[str, Any], ...]
    prompt: str | None
    changes: tuple[ToolChange, ...] = ()


def follow_tools(
    before: ConversationTools | None,
    records: Sequence[MessageRecord],
    tools: Sequence[dict[str, Any]],
    prompt: str | None,
    *,
    model: str,
    midway: bool,
) -> ConversationTools:
    """The start and the changes for the next request, given those of the last one.

    ``records`` are the messages it is built from, ``prompt`` and ``tools`` what holds now.
    Everything goes to the start when the model cannot take changes (``midway``), and when nothing
    before it is worth keeping: with the first message, after a summary, or for another model.
    """
    summary = next((record.id for record in records if record.source == COMPACT_SUMMARY_SOURCE), "")
    fresh = ConversationTools((model, summary), tuple(tools), prompt)
    if not midway or before is None or before.key != fresh.key or (before.prompt is None) != (prompt is None):
        return fresh
    replied = any(record.message.get("role") == "assistant" for record in records)
    if not replied:
        return fresh

    positions = {record.id: index for index, record in enumerate(records)}
    # A rewind takes messages back and reuses their ids: never come between a call and its result.
    inside = {
        records[index - 1].id for index in range(1, len(records)) if records[index].message.get("role") == "tool"
    }
    changes = tuple(change for change in before.changes if change.after in positions and change.after not in inside)

    held = tools_after(before.tools, [change.message for change in changes])
    current = {str(tool.get("name") or ""): tool for tool in tools}
    added = [tool for name, tool in current.items() if held.get(name) != tool and not _offers_less(held.get(name), tool)]
    removed = [name for name in held if name not in current and name != SUGGEST_BLOCKS]

    guidance, sections = _split(prompt or "")
    start_guidance, start = _split(before.prompt or "")
    last = changes[-1] if changes else None
    known = last.guidance if last is not None else frozenset(start_guidance)
    said = dict(last.sections) if last is not None else {}
    news = [text for text in guidance if text not in known]
    head = dict(start)
    for name, text in sections.items():
        if name in head:
            grown = _grown_lines(name, head[name], text) if name in _LISTS else None
            if grown is None:
                head[name] = text
            elif grown and said.get(name) != grown:
                said[name] = grown
                news.append(grown)
        elif said.get(name) != text:
            said[name] = text
            news.append(text)
    head = {name: text for name, text in head.items() if name in sections}
    gone = [name for name in said if name not in sections]
    for name in gone:
        del said[name]

    if head != start:
        plain = [text for name, text in system_prompt_parts(before.prompt or "") if name in PLAIN_PARTS]
        before = replace(before, prompt="\n\n".join([*plain, *head.values()]) + "\n")
    if added or removed or news or gone:
        message = {
            "role": "system", "content": _told([str(tool["name"]) for tool in added], removed, news, gone),
            "tools_added": added, "tools_removed": removed,
        }
        after = records[-1].id
        changes = (*changes, ToolChange(after, message, frozenset(guidance), tuple(said.items())))
    return replace(before, changes=changes)


def _split(prompt: str) -> tuple[list[str], dict[str, str]]:
    """The paragraphs that go with the tools, and the headed sections by name."""
    guidance: list[str] = []
    sections: dict[str, str] = {}
    for name, text in system_prompt_parts(prompt):
        if name in PLAIN_PARTS:
            guidance += [part for part in text.split("\n\n") if part.strip() and not part.startswith(TOOL_LIST_LINE)]
        else:
            sections[name] = f"{sections[name]}\n\n{text}" if name in sections else text
    return guidance, sections


def _grown_lines(name: str, before: str, now: str) -> str | None:
    """What ``now`` says besides ``before``, empty when it only says less; None when they disagree.

    A group of tools that is not what it was is said again: the later line counts.
    """
    old, new = before.splitlines(), now.splitlines()
    if set(new) <= set(old):
        return ""
    if name == MORE_TOOLS or set(old) <= set(new):
        return "\n".join([f"# {name}", "", *(line for line in new if line not in old)])
    return None


def _offers_less(held: dict[str, Any] | None, tool: dict[str, Any]) -> bool:
    """The tool that names missing abilities names fewer after each one that is added. The older one still does."""
    if held is None or tool.get("name") != SUGGEST_BLOCKS:
        return False
    return set(_named_blocks(tool)) <= set(_named_blocks(held))


def _named_blocks(tool: dict[str, Any]) -> list[str]:
    return tool["parameters"]["properties"]["blocks"]["items"]["enum"]


def _told(added: list[str], removed: list[str], news: list[str], gone: list[str]) -> str:
    lines = ["Your tools or instructions changed at this point of the conversation."]
    if added:
        lines.append(f"Available from here on, as defined here: {', '.join(added)}.")
    if removed:
        lines.append(f"No longer available, do not call them: {', '.join(removed)}. What you were told about them no longer applies.")
    if gone:
        lines.append(f"These instructions no longer apply: {', '.join(gone)}.")
    if not news:
        return " ".join(lines)
    lines.append("What follows applies from here on, and replaces what you were told before where the two differ.")
    return "\n\n".join([" ".join(lines), *news])


__all__ = ["ConversationTools", "ToolChange", "follow_tools"]
