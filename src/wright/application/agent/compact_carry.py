"""What goes into the next requests ahead of a summary, word for word.

A summary retells. What must not be retold is copied by Wright: the user's own
messages and answers, the skills being followed, and pointers to files, results and work
that exist outside the request. Project instructions, the plan and the tools need
nothing here; every request states them anew.

It is all fixed when the summary is written, so later requests share a prefix.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from ...common.constants import BYTES_PER_TOKEN, DEFAULT_CONTEXT_LIMIT
from ...domain.model.mcp import mcp_server_of
from ...domain.model.recorded_call import call_line
from ...domain.model.session import (
    COMPACT_SUMMARY_SOURCE,
    USER_AUTHORED_SOURCES,
    Session,
)
from ...domain.model.session.quotes import with_quotes
from ...domain.model.session.side import MAIN_CONVERSATION_SOURCE
from ...domain.model.session.user_text import user_words
from ...domain.model.tool_names import (
    FILE_CHANGE_TOOLS,
    READ_RESULT,
    SHELL,
    SPAWN_AGENT,
    WEB_FETCH,
    called_tool,
)
from ...utils.token_counter import estimate_tokens
from .context import user_questions

# Upper bounds in tokens. A small window gets a tenth of itself for each group.
_USER_TOKENS = 20_000
_SKILL_TOKENS = 5_000
_ALL_SKILLS_TOKENS = 25_000
_FILES = 5
_RUNNING = 10
_ENDED = 10
_SKILL_KEY = "skill:"
_RESULTS = 40
_RESULT_TOKENS = 2_000
# A shorter one is as good as told.
_LEAST_RESULT_TOKENS = 60
# A file can be read again. These may say something else by now, take minutes or change something.
_ONCE = frozenset({SHELL, "shell_output", WEB_FETCH, SPAWN_AGENT, "wait_agent"})
_EARLIER_RESULTS = "<earlier-results>\nResults from before, oldest first"
_EARLIER_RESULTS_END = "\n</earlier-results>\n\n"


def carried_over(session: Session, context_limit: int | None, *, reads_results: bool = False) -> str:
    """The text that comes before the summary; empty when there is nothing to carry.

    ``reads_results``: the agent has the tool that reads earlier results.
    """
    share = (context_limit or DEFAULT_CONTEXT_LIMIT) // 10
    parts = [
        _skills(session, min(_ALL_SKILLS_TOKENS, share)),
        _user_messages(session, min(_USER_TOKENS, share)),
        _changed_files(session),
        _earlier_results(session, min(_RESULT_TOKENS, share // 2)) if reads_results else "",
        _running_work(session),
        _ended_agents(session),
    ]
    return "\n\n".join(part for part in parts if part)


def _user_messages(session: Session, budget: int) -> str:
    kept: list[str] = []
    left_out = ""
    # A side conversation has those of the main one only to look at.
    records = [record for record in session.message_records if record.source != MAIN_CONVERSATION_SOURCE]
    asked = user_questions(records)
    for record in reversed(records):
        message, content = record.message, record.message.get("content")
        if not isinstance(content, str):
            continue
        question, attached = "", False
        if message.get("role") == "tool" and message.get("tool_call_id") in asked:
            question, words = _answer(content)
        elif record.source in USER_AUTHORED_SOURCES:
            words, attached = user_words(content)
            words = with_quotes(words.strip(), message.get("quotes") or ())
        else:
            continue
        if not words:
            continue
        if budget <= 0:
            left_out = " Older ones were left out."
            break
        question = _shorten(question, budget // 4)
        budget -= estimate_tokens(question)
        cost = estimate_tokens(words)
        if cost > budget:
            words = _shorten(words, budget)
        if words and message.get("role") == "tool":
            kept.append(f"<answer to={json.dumps(question, ensure_ascii=False)}>\n{words}\n</answer>")
        elif words:
            kept.append(f"<message>\n{words}{' [attached content left out]' if attached else ''}\n</message>")
        else:
            left_out = " Older ones were left out."
        budget -= cost
    if not kept:
        return ""
    return (
        "<user-messages>\nThe user's own messages and answers so far, word for word, oldest first. The summary after them says "
        f"what has been done since; do not do that again.{left_out}\n" + "\n".join(reversed(kept)) + "\n</user-messages>"
    )


def _answer(content: str) -> tuple[str, str]:
    """The question and what the user answered; empty when there was no answer."""
    try:
        data = json.loads(content).get("data")
    except (ValueError, AttributeError):
        return "", ""
    if not isinstance(data, dict) or not isinstance(data.get("answer"), str):
        return "", ""
    return str(data.get("question") or "a question"), data["answer"].strip()


def _skills(session: Session, budget: int) -> str:
    """The newest copy of each loaded skill, the most recently loaded first in line for the room."""
    kept: list[str] = []
    seen: set[str] = set()
    for record in reversed(session.message_records):
        payload = _instruction(record.message)
        key = str(payload.get("retention_key") or "") if payload else ""
        if not key.startswith(_SKILL_KEY) or key in seen:
            continue
        seen.add(key)
        data = payload.get("data")
        body = str(data.get("body") or "") if isinstance(data, dict) else ""
        room = min(_SKILL_TOKENS, budget)
        if not body or room <= 0:
            continue
        cost = estimate_tokens(body)
        name = key.removeprefix(_SKILL_KEY)
        cut = cost > room
        text = _head(body, room) if cut else body
        note = "\n[… cut here; call load_skill for the rest]" if cut else ""
        root = str(data.get("skill_root") or "")
        kept.append(f"<skill id={json.dumps(name, ensure_ascii=False)} root={json.dumps(root, ensure_ascii=False)}>\n{text}{note}\n</skill>")
        budget -= min(cost, room)
    if not kept:
        return ""
    return "<loaded-skills>\nSkills loaded earlier; they still apply.\n" + "\n".join(reversed(kept)) + "\n</loaded-skills>"


def _changed_files(session: Session) -> str:
    paths: dict[str, None] = {}
    for record in reversed(list(session.tool_executions.values())):
        name, arguments = called_tool(record.call.name, record.call.arguments)
        if name in FILE_CHANGE_TOOLS and record.result is not None and record.result.ok:
            path = str(arguments.get("file") or "")
            if path:
                paths.setdefault(path)
        if len(paths) == _FILES:
            break
    if not paths:
        return ""
    return (
        "<changed-files>\nFiles you changed last. Their contents are no longer in this conversation; "
        "read them again before editing.\n" + "\n".join(paths) + "\n</changed-files>"
    )


def _earlier_results(session: Session, budget: int) -> str:
    """The newest results that cannot be had again, by the id that ``read_result`` takes."""
    calls = {
        str(call.get("id") or ""): call_line(call.get("function") or {})
        for record in session.message_records for call in record.message.get("tool_calls") or ()
    }
    lines: list[str] = []
    for record in reversed(session.message_records):
        content = record.message.get("content")
        name, about = calls.get(str(record.message.get("tool_call_id") or ""), ("", ""))
        if record.message.get("role") != "tool" or not isinstance(content, str) or not (name in _ONCE or mcp_server_of(name)):
            continue
        if estimate_tokens(content) < _LEAST_RESULT_TOKENS:
            continue
        line = f"{name}: {about} -> {record.id}"
        budget -= estimate_tokens(line)
        if budget < 0 or len(lines) == _RESULTS:
            break
        lines.append(line)
    if not lines:
        return ""
    return (
        f"{_EARLIER_RESULTS}, each with its id after it; they are no longer sent. {READ_RESULT} with the id gives one "
        "as it was. Run something again only for how things are now.\n" + "\n".join(reversed(lines)) + _EARLIER_RESULTS_END.rstrip()
    )


def names_earlier_results(session: Session) -> bool:
    """Whether the latest summary names results to read."""
    latest = next((record for record in reversed(session.message_records) if record.source == COMPACT_SUMMARY_SOURCE), None)
    return latest is not None and _EARLIER_RESULTS in str(latest.message.get("content"))


def without_earlier_results(content: str) -> str:
    """A summary for another session, where the ids of the results mean something else."""
    # Wright's list comes after what the user wrote, and no line of it holds a line break.
    start = content.rfind(_EARLIER_RESULTS)
    end = content.find(_EARLIER_RESULTS_END, start)
    return content if start < 0 or end < 0 else content[:start] + content[end + len(_EARLIER_RESULTS_END):]


def _running_work(session: Session) -> str:
    lines = [
        f"command {record.command_id}: {_line(record.command)}"
        for record in session.list_commands() if record.disposition == "running"
    ]
    lines += [f"agent {task['id']}: {_line(task.get('task') or '')}"
              for task in _running_agents(session.control_plane.tree(None))]
    if not lines:
        return ""
    return (
        "<running-work>\nStill running when the conversation was compacted. Do not start these again; "
        "check on them when you need them.\n" + "\n".join(lines[:_RUNNING]) + "\n</running-work>"
    )


def _ended_agents(session: Session) -> str:
    """Those that can go on, the newest last. A summary has no reason to keep their ids."""
    plane = session.control_plane
    ended = [
        task for task in plane.tree(None)
        if task.get("status") not in {"pending", "running"} and plane.transcript(task["id"]) is not None
    ]
    if not ended:
        return ""
    lines = [
        f"{task['id']}: " + " - ".join(filter(None, (
            _line(task.get("agent") or ""), _line(task.get("title") or ""), _line(task.get("last_message") or task.get("task") or ""),
        )))
        for task in sorted(ended, key=lambda task: task.get("ended_at") or 0)[-_ENDED:]
    ]
    return (
        "<subagents>\nSubagents you had before, each with what it did last. They keep what they read and did: spawn_agent with "
        "the id as agent_task_id has one go on.\n" + "\n".join(lines) + "\n</subagents>"
    )


def _running_agents(nodes: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    for node in nodes:
        if node.get("status") in {"pending", "running"}:
            yield node
        yield from _running_agents(node.get("children") or ())


def _instruction(message: dict[str, Any]) -> dict[str, Any] | None:
    content = message.get("content")
    if message.get("role") != "tool" or not isinstance(content, str) or '"instruction"' not in content:
        return None
    try:
        payload = json.loads(content)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) and payload.get("retention") == "instruction" else None


def _line(text: Any) -> str:
    return " ".join(str(text).split())[:200]


def _head(text: str, tokens: int) -> str:
    # Tokens are estimated from bytes, so text is cut by bytes too.
    return text.encode("utf-8")[: tokens * BYTES_PER_TOKEN].decode("utf-8", "ignore")


def _shorten(text: str, tokens: int) -> str:
    """Start and end of a message that does not fit; nothing when hardly any of it would."""
    if estimate_tokens(text) <= tokens:
        return text
    if tokens < 50:
        return ""
    half = tokens * BYTES_PER_TOKEN // 2
    data = text.encode("utf-8")
    return f"{data[:half].decode('utf-8', 'ignore')}\n[… cut …]\n{data[-half:].decode('utf-8', 'ignore')}"


__all__ = ["carried_over", "names_earlier_results", "without_earlier_results"]
