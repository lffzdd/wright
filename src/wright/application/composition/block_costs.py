"""What each block adds to every request, in estimated tokens."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ...domain.model.blocks import (
    BACKGROUND,
    BASICS,
    BLOCK_IDS,
    BLOCKS,
    COMMANDS,
    IMAGES,
    INSTRUCTIONS,
    MCP,
    PRESETS,
    PROJECT,
    SKILLS,
    block_of,
    preset_of,
)
from ...domain.model.llm.tool_lookup import is_held_back
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import READ_RESULT, SHELL
from ...domain.prompt import TOOL_LIST_LINE
from ...domain.protocol import encode_tools
from ...infrastructure.storage.project_instructions import instruction_sources
from ...infrastructure.tools.block_tools import WORTH_SUGGESTING, suggest_blocks_tool
from ...utils.token_counter import estimate_tokens, estimate_tools_tokens
from ..agent.components import PreparedTools
from ..tool_execution.tool_search import DISCOVERY_TOOL_NAMES

RenderPrompt = Callable[[PreparedTools], str]


def describe_blocks(
    tools: Sequence[Tool], render: RenderPrompt, chosen: Collection[str], *,
    prepare: Callable[[Any, Sequence[Tool], Collection[str]], PreparedTools], left_out: Collection[str] = (),
    lookup: str = "",
) -> dict[str, Any]:
    """Every block with its tools and its share of the system prompt.

    A block's share is what the prompt loses without it, so the parts add up to what is really sent, but for
    a sentence two blocks share. With ``lookup`` rarely used tools are only named in the prompt. ``left_out`` blocks make no difference to which preset this is.
    """
    # Costs nothing until a long pause has left results out.
    tools = [tool for tool in tools if tool.name != READ_RESULT]
    session = SimpleNamespace(disabled_mcp_servers=(), execution_mode="sandbox")
    everything = prepare(session, tools, BLOCK_IDS)
    schemas, names = encode_tools(everything.tools, lookup=lookup)
    cost = {names[schema["name"]]: estimate_tools_tokens([schema]) for schema in schemas if not is_held_back(schema)}
    whole = estimate_tokens(render(everything))

    def tools_in(owner: str) -> list[dict[str, Any]]:
        listed = [
            {"name": tool.name, "tokens": cost.get(tool.name, 0)} for tool in everything.tools
            if block_of(tool.name) == owner and tool.name not in DISCOVERY_TOOL_NAMES
        ]
        return sorted(listed, key=lambda item: -item["tokens"])

    rows = []
    # Reading, editing and commands share much of what is said about working in a project, so each is weighed as
    # what it adds to those before it.
    steps = [estimate_tokens(render(prepare(session, tools, BASICS[:count]))) for count in range(len(BASICS) + 1)]
    for block in BLOCKS:
        if block.id in BASICS:
            place = BASICS.index(block.id)
            prompt = max(0, steps[place + 1] - steps[place])
        else:
            without = prepare(session, tools, [name for name in BLOCK_IDS if name != block.id])
            prompt = max(0, whole - estimate_tokens(render(without)))
        listed = tools_in(block.id)
        rows.append({
            "id": block.id, "group": block.group, "switch": block.switch, "tools": listed, "prompt_tokens": prompt,
            "tokens": prompt + sum(item["tokens"] for item in listed), "needs": needs_of(block.id, tools),
        })
    basic = tools_in("")
    # Without background commands the shell describes itself more briefly; the block that adds them pays for the rest.
    alone = prepare(session, tools, (COMMANDS,))
    short_shell = sum(estimate_tools_tokens([schema]) for schema in alone.schemas if alone.names[schema["name"]] == SHELL)
    for row in rows:
        if row["id"] == COMMANDS and row["tools"]:
            longer = row["tools"][0]["tokens"] - short_shell
            row["tools"][0]["tokens"] = short_shell
            row["tokens"] -= longer
            background = next(item for item in rows if item["id"] == BACKGROUND)
            background["tokens"] += longer
            background["prompt_tokens"] += longer
    unusable = {row["id"] for row in rows if row["needs"]}
    offered = [name for name in WORTH_SUGGESTING if name not in unusable and (name in chosen or name not in left_out)]
    offer = suggest_blocks_tool(offered)
    return {
        "blocks": rows,
        "on": [name for name in chosen if name not in unusable],
        "preset": preset_of(chosen, unusable={*unusable, *left_out}),
        "presets": {name: list(ids) for name, ids in PRESETS.items()},
        "basic": {"tools": basic, "prompt_tokens": steps[0], "tokens": steps[0] + sum(item["tokens"] for item in basic)},
        # The tool that says which block is missing is there while one of these is.
        "offer": {
            "tokens": estimate_tools_tokens(
                [{"name": offer.name, "description": offer.description, "parameters": offer.parameters}]) if offer else 0,
            "blocks": offered,
        },
        # tool_search and call_tool come along with the first block that has rarely used tools.
        "lookup": {
            "tokens": sum(cost.get(name, 0) for name in DISCOVERY_TOOL_NAMES),
            "blocks": sorted({block_of(tool.name) for tool in tools if tool.defer_to_model} - {"", *unusable}),
        },
    }


def prompt_of(
    block_id: str, tools: Sequence[Tool], render: RenderPrompt, *,
    prepare: Callable[[Any, Sequence[Tool], Collection[str]], PreparedTools],
) -> str:
    """What the system prompt says only because of this block, word for word: what its share in ``describe_blocks`` weighs.

    A sentence that the block only makes longer is there in full. An unknown id stands for what is always said.
    """
    tools = [tool for tool in tools if tool.name != READ_RESULT]
    session = SimpleNamespace(disabled_mcp_servers=(), execution_mode="sandbox")
    if block_id not in BLOCK_IDS:
        return render(prepare(session, tools, ())).strip()
    if block_id in BASICS:
        place = BASICS.index(block_id)
        having, without = BASICS[:place + 1], BASICS[:place]
    else:
        having, without = BLOCK_IDS, tuple(name for name in BLOCK_IDS if name != block_id)
    more, less = prepare(session, tools, having), prepare(session, tools, without)
    said = _added(render(more), render(less))
    if block_id == BACKGROUND:
        # It also pays for what the shell then says about them.
        said += _added(*(_shell_words(side) for side in (more, less)))
    return "\n\n".join(said)


def _shell_words(prepared: PreparedTools) -> str:
    """What the shell says about itself and its parameters."""
    shell = next((tool for tool in prepared.tools if tool.name == SHELL), None)
    if shell is None:
        return ""
    known = shell.parameters.get("properties", {}).items()
    return "\n\n".join([shell.description, *(f"{name}: {about.get('description', '')}" for name, about in known)])


def _added(text: str, before: str) -> list[str]:
    """The paragraphs of a text without the sentences it had before."""
    known = {sentence.strip() for paragraph in _paragraphs(before) for sentence in paragraph}
    listed = next((_listed(sentence) for sentence in known if sentence.startswith(TOOL_LIST_LINE)), [])
    kept = []
    for paragraph in _paragraphs(text):
        new = []
        for sentence in paragraph:
            if sentence.startswith(TOOL_LIST_LINE):
                # Of the list of all tools only the names that came along.
                names = [name for name in _listed(sentence) if name not in listed]
                sentence = f"{TOOL_LIST_LINE} {', '.join(names)}." if names else ""
            if sentence.strip() and sentence.strip() not in known:
                new.append(sentence)
        if new:
            kept.append("".join(new).strip())
    return kept


def _paragraphs(text: str) -> list[list[str]]:
    """Each with its sentences and lines, which keep the space after them."""
    return [re.findall(r"[^\n]+?(?:[.!?](?=\s)[ ]*\n?|\n|$)", f"{paragraph}\n") for paragraph in text.split("\n\n")]


def _listed(sentence: str) -> list[str]:
    return [name for name in re.split(r"[,\s]+", sentence.strip().removeprefix(TOOL_LIST_LINE).strip(" .")) if name]


def name_instructions(view: dict[str, Any], root: Path | None) -> None:
    """Say which files the project's instructions come from, each with its own share."""
    row = next(row for row in view["blocks"] if row["id"] == PROJECT)
    row["files"] = [
        {"path": path, "personal": personal, "tokens": estimate_tokens(text)}
        for path, personal, text in instruction_sources(root)
    ]


def needs_of(block_id: str, tools: Sequence[Tool]) -> str:
    """What has to be set up before the block does anything: ``model``, ``server`` or ``setup``."""
    own = [tool for tool in tools if block_of(tool.name) == block_id]
    if block_id == MCP:
        return "" if own else "server"
    if block_id == IMAGES and own and not own[0].stub_to_model:
        return "model"
    return "" if own or block_id in {SKILLS, PROJECT, INSTRUCTIONS} else "setup"


__all__ = ["RenderPrompt", "describe_blocks", "name_instructions", "needs_of", "prompt_of"]
