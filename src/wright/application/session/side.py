"""What a side conversation knows of the main one.

Before its first turn it takes over the messages of the main conversation as
they are, so the provider's cached prefix is reused. Before later turns it is
told what happened there since. Both come from the main session's checkpoint,
which is saved after every step, also when another process runs that session.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from ...domain.model.llm.model_adapters import has_responses_state
from ...domain.model.session import COMPACT_SUMMARY_SOURCE, MessageRecord, Session
from ...domain.model.session.conversation import USER_AUTHORED_SOURCES
from ...domain.model.session.quotes import for_model
from ...domain.model.session.session import CUT_OFF_REPLY, INTERACTIVE_SESSION_LABEL
from ...domain.model.session.side import (
    MAIN_CONVERSATION_SOURCE,
)
from ..agent.compact_carry import without_earlier_results
from ..agent.context import since_last_summary

CopyFiles = Callable[[Session, Session], None]

_INTRODUCTION = """\
<side-conversation main-through="{through}">
Everything above is the main conversation of this session, copied for reference. From here on you are in \
a side conversation: a small window next to it, where the user asks things without disturbing the main task. \
{state}
- Only what the user writes after this note is asked of you. Do not continue the main task, its plan or its open \
requests, and do not speak as if you were doing that work.
- Answer questions. Read and search files whenever the conversation does not settle the answer, and check the files \
themselves for how things are now: they may have changed since.
- Change files, or run commands that change something, only when the user asks for that change here. Then keep it \
small, and leave alone what the main task is working on.
- Subagents are not available here.
Be brief, and use the language of the question.
</side-conversation>"""
_PROGRESS = """\
<main-conversation-progress main-through="{through}">
Since you last heard from it, this happened in the main conversation. It is for reference and asks nothing of you. {state}
{text}
</main-conversation-progress>"""
_WORKING = (
    "The main task is running right now: what is marked above as interrupted, unfinished or cut off is in fact still going on."
)
_IDLE = "The main task is not running at the moment."

_THROUGH = re.compile(r'main-through="msg_(\d+)"')
_PROGRESS_LIMIT = 24_000
_MESSAGE_LIMIT = 4_000
_RESULT_LIMIT = 600


def new_side_session(main: Session, side_id: str) -> Session:
    """An empty side conversation, in the directory and with the model of ``main``."""
    side = Session.create(
        INTERACTIVE_SESSION_LABEL, main.workspace_dir, main.max_steps, session_id=side_id,
        project_root=main.project_root, environment=main.environment, execution_mode=main.execution_mode,
        base_commit=main.base_commit, branch_name=main.branch_name, base_branch=main.base_branch,
    )
    side.model_name, side.reasoning_effort = main.model_name, main.reasoning_effort
    side.llm_transport = main.llm_transport
    side.disabled_mcp_servers = list(main.disabled_mcp_servers)
    side.blocks = None if main.blocks is None else list(main.blocks)
    side.work = None if main.work is None else dict(main.work)
    return side


def follow_main(side: Session, main: Session, copy_files: CopyFiles, *, working: bool) -> None:
    """Give the side conversation what the main one, as saved, holds that it has not seen."""
    state = _WORKING if working else _IDLE
    seen = _seen_through(side)
    through = _settled_through(main)
    if seen is None:
        copy_files(main, side)
        _copy_messages(main, side)
        _tell(side, _INTRODUCTION.format(through=f"msg_{through}", state=state))
        return
    text = _progress(record for record in main.message_records if _number(record) > seen)
    if text:
        _tell(side, _PROGRESS.format(through=f"msg_{max(seen, through)}", state=state, text=text))


def drop_responses_state(session: Session) -> None:
    """Let a model of any provider go on with what was copied from the main conversation."""
    if has_responses_state(record.message for record in session.message_records):
        for record in session.message_records:
            record.message.pop("provider_state", None)


def _tell(side: Session, text: str) -> None:
    side.append_message({"role": "user", "content": text}, source=MAIN_CONVERSATION_SOURCE)


def _copy_messages(main: Session, side: Session) -> None:
    for record in since_last_summary(main.message_records):
        if record.message.get("role") == "system":
            continue
        message = record.message
        if record.source == COMPACT_SUMMARY_SOURCE:
            message = {**message, "content": without_earlier_results(message["content"])}
        side.append_message(message, source=MAIN_CONVERSATION_SOURCE)
    if side.llm_transport != "responses":
        drop_responses_state(side)


def _number(record: MessageRecord) -> int:
    return int(record.id.rpartition("_")[2])


def _seen_through(side: Session) -> int | None:
    """The last message of the main conversation known here; None before the first turn."""
    for record in reversed(side.message_records):
        if record.source == MAIN_CONVERSATION_SOURCE and (found := _THROUGH.search(str(record.message.get("content")))):
            return int(found.group(1))
    return None


def _settled_through(main: Session) -> int:
    """The last message that stays as it is.

    A reply still being written, and the results that loading adds for calls
    still running, are not part of the saved conversation yet: their ids go to
    other messages later.
    """
    unfinished = {turn.message_id for turn in main.turns if turn.parsed.get("finish_reason") == CUT_OFF_REPLY}
    return max((
        _number(record) for record in main.message_records
        if record.id not in unfinished
        and (record.source in USER_AUTHORED_SOURCES or record.message.get("role") == "assistant")
    ), default=0)


def _progress(records: Any) -> str:
    """What was said and done, oldest first. The newest is kept when it is too much."""
    parts: list[str] = []
    for record in records:
        parts.extend(_told(record))
    kept: list[str] = []
    room = _PROGRESS_LIMIT
    for part in reversed(parts):
        room -= len(part)
        if room < 0:
            kept.append("[earlier parts left out]")
            break
        kept.append(part)
    return "\n\n".join(reversed(kept))


def _told(record: MessageRecord) -> list[str]:
    message = for_model(record.message)
    text = _short(message.get("content"), _MESSAGE_LIMIT)
    role = message.get("role")
    if role == "assistant":
        calls = [
            f"The agent called {call['function']['name']} {_short(call['function'].get('arguments'), _RESULT_LIMIT)}"
            for call in message.get("tool_calls") or () if isinstance(call.get("function"), dict)
        ]
        return [*([f"The agent wrote:\n{text}"] if text else []), *calls]
    if role == "tool":
        return [f"Result:\n{_short(message.get('content'), _RESULT_LIMIT)}"]
    return [f"The user wrote:\n{text}"] if record.source in USER_AUTHORED_SOURCES and text else []


def _short(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else "" if value is None else json.dumps(value, ensure_ascii=False)
    text = text.strip()
    return text if len(text) <= limit else f"{text[:limit]} […]"


__all__ = ["drop_responses_state", "follow_main", "new_side_session"]
