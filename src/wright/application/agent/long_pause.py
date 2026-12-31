"""Going on after a long pause without carrying every old tool result.

Providers keep the start of a conversation cached for a while. After a long pause
that is gone, and the next request pays for all of it again. Most of a long
conversation is tool output that did its work long ago, so this is when leaving it
out costs nothing extra. What people said and what the model answered always stays.
Tools that only a search brought in, and that nobody used lately, go too: another search finds them.

No model is asked. The records keep everything, and the ids left out are saved with
the session, so later requests and a restart keep the same beginning.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from urllib.parse import urlparse

from ...domain.model.session import USER_AUTHORED_SOURCES, Session
from ...domain.model.tool_names import TOOL_SEARCH, api_tool_name, called_tool
from ...utils import estimate_message_tokens
from .context import (
    ContextCompactor,
    ContextEntry,
    instruction_key,
    left_out_content,
    since_last_summary,
)

# ChatGPT sign-in, by the logs of real use: up to 1 h 23 of 23 pauses kept the cache, up to 3 h 9 of 11,
# up to 12 h 2 of 9, and none after that. Others say nothing, or that they keep it for hours.
LONG_PAUSE_SECONDS = 3 * 3600
# These say that they keep it for an hour at most.
_HOUR_HOSTS = ("api.anthropic.com", "api.moonshot.ai", "api.moonshot.cn")
# Less than this is not worth a change.
LEAST_SAVED_TOKENS = 20_000
# A short result says much for little, such as how a test run ended.
SHORT_RESULT_TOKENS = 300
# The newest results stay, for whoever goes on right where they stopped; the last three whatever their size.
RECENT_RESULT_TOKENS = 10_000
# A tool that was found stays when it was used, or found, since the last few messages of the user.
RECENT_USER_MESSAGES = 3


def long_pause_seconds(base_url: str) -> int:
    """How long a pause has to be for the provider at ``base_url`` to have dropped the conversation."""
    return 3600 if urlparse(base_url).hostname in _HOUR_HOSTS else LONG_PAUSE_SECONDS


def results_to_leave_out(
    session: Session, compactor: ContextCompactor,
) -> tuple[list[str], int]:
    """The results to leave out from now on, and about how many tokens that saves; none when it is too little."""
    entries = [ContextEntry(record.id, record.message, record.source) for record in since_last_summary(session.message_records)]
    recent = RECENT_RESULT_TOKENS
    chosen: list[str] = []
    saved = 0
    placeholders, folded = compactor.read_results(
        entries, conversation_key=session.session_id, unseen=session.unseen_results)
    unused = _unused_searches(entries)
    for index in range(len(entries) - 1, -1, -1):
        record_id, message = entries[index].record_id, entries[index].message
        if record_id is None or record_id in session.left_out_results or message.get("role") != "tool":
            continue
        text = placeholders.get(index)
        if record_id in folded and text is not None:
            # Out already, so nothing is saved; but with less to send, folding would bring it back.
            chosen.append(record_id)
            continue
        size = estimate_message_tokens(message)
        if index in unused:
            chosen.append(record_id)
            saved += max(0, size - estimate_message_tokens({**message, "content": left_out_content(message)}))
            continue
        recent -= size
        if text is None or recent >= 0:
            continue
        saving = size - estimate_message_tokens({**message, "content": text})
        if saving >= SHORT_RESULT_TOKENS:
            chosen.append(record_id)
            saved += saving
    return (chosen[::-1], saved) if saved >= LEAST_SAVED_TOKENS else ([], 0)


def _unused_searches(entries: Sequence[ContextEntry]) -> set[int]:
    """The searches for tools of which none was used lately, by position."""
    said = [index for index, entry in enumerate(entries) if entry.source in USER_AUTHORED_SOURCES]
    if len(said) <= RECENT_USER_MESSAGES:
        return set()
    # The newest message is the one that ends the pause.
    since = said[-RECENT_USER_MESSAGES - 1]
    used = {
        api_tool_name(_called(call.get("function") or {}))
        for entry in entries[since:] for call in entry.message.get("tool_calls") or ()
    }
    found = {}
    for index, entry in enumerate(entries[:since]):
        way, _, names = (instruction_key(entry.message) or "").partition(":")
        if way == TOOL_SEARCH and names:
            found[index] = {api_tool_name(name) for name in names.split(",")}
    return {index for index, names in found.items() if not names & used}


def _called(function: dict) -> str:
    name, arguments = str(function.get("name") or ""), function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return name
    return called_tool(name, arguments)[0] if isinstance(arguments, dict) else name


__all__ = ["LONG_PAUSE_SECONDS", "long_pause_seconds", "results_to_leave_out"]
