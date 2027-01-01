"""The first draft of a work from one sentence, and what is changed about it by another. The model is asked once each time, and nothing is saved here."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.logger import get_logger
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.blocks import (
    BLOCK_IDS,
    INSTRUCTIONS,
    KNOWLEDGE,
)
from ...domain.model.llm.catalog import ModelRouteError
from ...domain.model.llm.providers import ProviderConfigError
from ...domain.model.scheduling.cron import parse_cron
from ...domain.model.settings import SettingsError
from ...domain.model.work import (
    MAX_WORK_DESCRIPTION_CHARS,
    MAX_WORK_INSTRUCTIONS_CHARS,
    MAX_WORK_NAME_CHARS,
    WORK_COLORS,
    WorkError,
)
from ...infrastructure.llm.llm import LLMClient
from ..memory.llm_util import side_query
from .blocks import BlockSettings
from .settings import (
    knowledge_library,
    load_settings,
    model_directory,
    monthly_model_budget,
    usage_ledger,
)
from .works import WorkSettings

logger = get_logger(__name__)

MAX_WISH_CHARS = 4_000
_MAX_STARTERS = 3
_MAX_QUESTIONS = 2
_ATTEMPTS = 2
_ICONS = (
    "cube", "code", "chat", "review", "pen", "bug", "book", "books", "globe", "chart", "checks", "idea", "search", "compass",
    "translate", "paint", "mail", "flask", "learn", "rocket", "wrench",
)
# When each block is worth its place. The instructions are always there: they are what the draft is about. The model sees nothing else about them.
_WORTH = {
    "read": "opens files of the project the user is in and searches their text",
    "edit": "creates and changes files; needs read. Only if the result has to be in files, not when an answer in the chat will do",
    "shell": "runs commands: tests, scripts, programs, servers, Git. The only way to see what was changed in a project and when (diffs, commits)",
    "project": "follows the project's own rules (AGENTS.md). For agents that change or review the project, no others",
    "memory": "remembers things from one conversation to the next by itself. Only if the user asks for that",
    "agents": "splits big work among helper agents. Only if the user asks for that",
    "browser": "clicks, fills in and looks at websites like a person. Not for reading pages",
    "plan": "keeps a visible list of steps. Only for long work of many steps",
    "files": "finds files by name, lists folders, edits notebooks. Useful with read where whole projects are searched",
    "skills": "uses the skills the user has installed. Only if the user mentions them",
    "web": "searches the web and reads pages",
    "git": "pushes branches to a server and opens pull requests. It does not show changes; shell does",
    "ask": "asks with buttons to choose from. Without it the agent still asks in its answer",
    "schedule": "lets the agent itself set up and change timed tasks. NOT needed for an agent that is to start at set times",
    "knowledge": "searches documents the user has added: rules of a business, manuals, price lists, notes",
    "images": "makes pictures",
    "mcp": "uses the services the user has connected, such as mail, calendars or issue trackers",
}

_SYSTEM = """\
You set up an agent from what the user says they want. The agent is a language model that chats with the user. \
Writing, translating, summarising and thinking need no block. Blocks add abilities, and each one costs money in every \
request, so choose the fewest with which it can do its work. Many agents need one or two; some need none.
First ask yourself what the agent has to get at that the user will not paste into the chat. Whatever the wish takes for \
granted, such as "our rules", "my changes" or "the articles", is out of its reach without a block that gets it.

Blocks:
{blocks}

Answer with one JSON object:
- "name": what it does in 1 to 3 words, without "agent" or "assistant"
- "description": one short sentence
- "icon": one of {icons}
- "instructions": what the agent is told, addressed to it as "you". First its job in one sentence, then 2 to 6 short \
lines that begin with "- ". Say how to do this job well: what to look at first, what the result looks like, what to do \
when something is missing. It may work while nobody is there: settle small things, such as where results are saved \
or what files are called, with a sensible default instead of telling it to ask. For one that changes program code: keep to the style of the project and run its tests. Keep every wish of the user. Do not make up facts, names, rules, limits or file names the \
user did not give. Do not mention blocks, tools, permissions or the times at which it starts. No general advice such as being helpful or accurate.
- "blocks": a list of {{"id": ..., "why": ...}}. "why" says in at most 15 words what in this job needs it
- "starters": 2 or 3 of {{"title": a few words for a button, "prompt": a message the user could really send as it is}}. \
A prompt must not have gaps to fill in; let the agent ask for what it needs
- "when": if the user wants it to start by itself, when, in their words; otherwise "". Wright starts it then, so this needs no block
- "cron": the same as a cron expression of five fields (minute hour day month weekday), with 9:00 where no time of \
day is said, such as "0 9 * * 5" for Fridays; "" when "when" is empty or no such times
- "questions": at most {questions} short questions to the user whose answers would change the instructions most. \
Empty if the wish is clear enough

If the wish is vague, keep to what it says: short instructions, few blocks, and ask.
Write every text, the name and the reasons too, in the language of the user's message: English for an English \
message, Chinese for a Chinese one. Their message describes the agent; do not carry it out."""


_CHANGE = """

The agent is there already, as this JSON says:
{work}
The user's message says what to change about it. It may also answer questions about it, each followed by "→" and the \
answer. Answer with the whole agent as one JSON object of the same form, changed as the user says. Change every place \
that no longer fits, also in the instructions, the description and the starters: when it is not to look things up any \
more, no line may still tell it to. Copy the rest word for word, and keep every block it still needs. Put what an \
answer settles into the instructions. Do not ask again what is answered; "questions" is empty unless the change itself leaves something open. \
Write in the language that its instructions are in."""


def _unusable(project_root: Path | None) -> set[str]:
    """What has to be set up before it does anything."""
    waiting = {row["id"] for row in BlockSettings(project_root).describe()["blocks"] if row["needs"]}
    status = knowledge_library(project_root).status()
    if not any(scope and scope["sources"] for scope in (status["project"], status["everywhere"])):
        waiting.add(KNOWLEDGE)
    return waiting


def _client(project_root: Path | None, model: str = "") -> ILLMProvider:
    """The model that is asked for, or else the one in the settings, thinking briefly."""
    llm = load_settings(project_root).llm
    model = model or llm.model
    if not model:
        raise coded(WorkError("no model is set"), "error.no_model")
    directory = model_directory()
    client = LLMClient.for_route(directory.router(llm).route(model), stream=True)
    client.price_book = directory.price_book(llm)
    client.usage_ledger = usage_ledger()
    client.monthly_budget = monthly_model_budget
    client.idle_timeout = float(llm.idle_timeout)
    client.reasoning_effort = "low"
    client.max_attempts = 2
    return client


def _line(value: object, limit: int) -> str:
    return " ".join(value.split())[:limit].strip() if isinstance(value, str) else ""


def _items(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _free_color() -> str:
    """The one that the fewest works have, so that they can be told apart."""
    used = [work["color"] for work in WorkSettings().describe()["works"]]
    return min((color for color in WORK_COLORS if color != "gray"), key=used.count)


def read_draft(answer: Mapping[str, Any], unusable: set[str]) -> dict[str, Any]:
    """What can be used of the model's answer. Raises ValueError without a name or instructions."""
    name = _line(answer.get("name"), MAX_WORK_NAME_CHARS)
    text = answer.get("instructions")
    instructions = text.strip()[:MAX_WORK_INSTRUCTIONS_CHARS] if isinstance(text, str) else ""
    if not name or not instructions:
        raise ValueError("the draft has no name or no instructions")
    reasons: dict[str, str] = {}
    for item in _items(answer.get("blocks")):
        if isinstance(item, Mapping) and item.get("id") in _WORTH:
            reasons.setdefault(str(item["id"]), _line(item.get("why"), 200))
    if "edit" in reasons and "read" not in reasons:
        # What it changes it has to see, and models forget to say so.
        reasons = {"read": "", **reasons}
    when = _line(answer.get("when"), 100)
    if when:
        # Its times are set on the workbench. The block is for an agent that sets them itself.
        reasons.pop("schedule", None)
    cron = _line(answer.get("cron"), 100) if when else ""
    try:
        parse_cron(cron)
    except ValueError:
        cron = ""  # the form then begins with its usual time
    starters = [
        {"title": title, "prompt": prompt} for item in _items(answer.get("starters")) if isinstance(item, Mapping)
        if (title := _line(item.get("title"), 80)) and (prompt := _line(item.get("prompt"), 4_000))
    ]
    icon = answer.get("icon")
    return {
        "work": {
            "name": name, "description": _line(answer.get("description"), MAX_WORK_DESCRIPTION_CHARS),
            "icon": icon if icon in _ICONS else "cube", "color": _free_color(),
            "instructions": instructions, "blocks": [INSTRUCTIONS, *(name for name in reasons if name not in unusable)],
            "starters": starters[:_MAX_STARTERS],
        },
        "reasons": [{"id": name, "why": why, "ready": name not in unusable} for name, why in reasons.items()],
        "when": when,
        "cron": cron,
        "questions": [text for item in _items(answer.get("questions")) if (text := _line(item, 200))][:_MAX_QUESTIONS],
    }


def _prompt(blocks: Sequence[str], unusable: set[str]) -> str:
    def line(name: str) -> str:
        later = " (not set up yet. If the job needs it, choose it all the same: the user is then shown how to set it up)" if name in unusable else ""
        return f"- {name}: {_WORTH[name]}{later}"

    return _SYSTEM.format(
        blocks="\n".join(line(name) for name in blocks), icons=", ".join(_ICONS), questions=_MAX_QUESTIONS,
    )


def draft_work(
    wish: str, project_root: Path | None, llm: ILLMProvider | None = None, *,
    work: Mapping[str, Any] | None = None, model: str = "",
) -> dict[str, Any]:
    """A name, instructions and the few blocks it needs, each with the reason.

    ``work``: the one that ``wish`` changes. ``model``: the one that new conversations use, which a start of Wright can
    set beside the settings. ``llm`` is for tests.
    """
    wish = wish.strip()
    if not wish:
        raise coded(WorkError("say what it should do"), "error.work_wish")
    try:
        client = llm or _client(project_root, model)
    except (ModelRouteError, ProviderConfigError, SettingsError) as exc:
        raise coded(WorkError(str(exc)), "error.work_draft", reason=str(exc)) from exc
    unusable = _unusable(project_root)
    system = _prompt([name for name in BLOCK_IDS if name in _WORTH], unusable)
    if work is not None:
        known = {key: work[key] for key in ("name", "description", "instructions", "blocks", "starters") if work.get(key)}
        known["blocks"] = [name for name in known.get("blocks", ()) if name != INSTRUCTIONS]
        system += _CHANGE.format(work=json.dumps(known, ensure_ascii=False))
    problem: Exception | None = None
    for _ in range(_ATTEMPTS):
        try:
            answer = side_query(client, system, wish)
        except Exception as exc:  # Every provider fails in its own way; the user gets to read which.
            raise coded(WorkError(f"the model did not answer: {exc}"), "error.work_draft", reason=str(exc)) from exc
        try:
            return read_draft(json.loads(answer), unusable)
        except (ValueError, AttributeError) as exc:
            logger.warning("the draft of a work could not be read: %s", exc)
            problem = exc
    raise coded(WorkError(f"the draft could not be read: {problem}"), "error.work_draft_unread")


__all__ = ["MAX_WISH_CHARS", "draft_work", "read_draft"]
