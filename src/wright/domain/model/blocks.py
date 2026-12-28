"""The blocks an agent is put together from.

A block is a whole ability: its tools, what the system prompt says about them and the work it does in the
background. What no block claims is always there: the five basic tools and the few Wright adds by itself, such as
``tool_search``. Permissions, the sandbox and the check of what leaves the machine are not blocks.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from .mcp import MCP_TOOL_PREFIX

MEMORY = "memory"
SKILLS = "skills"
KNOWLEDGE = "knowledge"
AGENTS = "agents"
BACKGROUND = "background"
PLAN = "plan"
MCP = "mcp"
IMAGES = "images"


@dataclass(frozen=True)
class Block:
    id: str
    group: str
    tools: frozenset[str] = frozenset()
    # The setting that also has to be on, for blocks that had a switch of their own first.
    switch: str = ""


def _block(block_id: str, group: str, *tools: str, switch: str = "") -> Block:
    return Block(block_id, group, frozenset(tools), switch)


# In the order the board shows them: what costs most comes first.
BLOCKS: tuple[Block, ...] = (
    _block(MEMORY, "knowledge", "memory_write", "memory_search", "memory_read", "memory_update", "memory_forget",
           "memory_space", "commitment_create", "commitment_update", switch="memory.enabled"),
    _block(AGENTS, "teamwork", "spawn_agent", "message_agent", "merge_agent", "wait_agent", "cancel_agent",
           "get_agent", "get_agent_tree"),
    _block("browser", "online", "browser_open", "browser_read", "browser_act", "browser_screenshot", "browser_eval"),
    _block(BACKGROUND, "code", "shell_output", "shell_kill", "list_commands"),
    _block(PLAN, "code", "update_plan"),
    _block("files", "code", "glob", "ls", "notebook_edit", "code_lookup"),
    _block(SKILLS, "knowledge", "load_skill"),
    _block("web", "online", "web_fetch", "http_request", "web_search"),
    _block("git", "code", "git_push", "create_pull_request", "report_findings"),
    _block("ask", "teamwork", "ask_user"),
    _block("schedule", "teamwork", "manage_loop", "create_schedule", "get_schedule", "list_schedules",
           "pause_schedule", "resume_schedule", "cancel_schedule", "list_schedule_runs", "get_schedule_run",
           "wait_schedule_run", "cancel_schedule_run"),
    _block(KNOWLEDGE, "knowledge", "knowledge_search", switch="knowledge.enabled"),
    _block(IMAGES, "online", "generate_image"),
    _block(MCP, "online"),
)
BLOCK_IDS: tuple[str, ...] = tuple(block.id for block in BLOCKS)
_BY_ID: Mapping[str, Block] = {block.id: block for block in BLOCKS}
_BY_TOOL: Mapping[str, str] = {tool: block.id for block in BLOCKS for tool in block.tools}

# Sets with a name. ``all`` also takes in the blocks of later versions.
PRESETS: Mapping[str, tuple[str, ...]] = {
    "minimal": (),
    "coding": (AGENTS, BACKGROUND, PLAN, "files", SKILLS, "web", "git", "ask", MCP),
    "all": BLOCK_IDS,
}


def block(block_id: str) -> Block:
    return _BY_ID[block_id]


def block_of(tool_name: str) -> str:
    """The block a tool belongs to; empty for one that is always there."""
    if tool_name.startswith(MCP_TOOL_PREFIX):
        return MCP
    return _BY_TOOL.get(tool_name, "")


def expand(values: Iterable[str]) -> tuple[str, ...]:
    """The block ids a list of ids and preset names stands for, in its order. Unknown names are left out."""
    chosen: dict[str, None] = {}
    for value in values:
        for name in PRESETS.get(value, (value,)):
            if name in _BY_ID:
                chosen.setdefault(name)
    return tuple(chosen)


def preset_of(chosen: Collection[str], *, unusable: Collection[str] = ()) -> str:
    """The preset that is this set, or nothing. ``unusable`` blocks cannot be on now and make no difference."""
    left_out = set(unusable)
    wanted = set(chosen) - left_out
    return next((name for name, ids in PRESETS.items() if set(ids) - left_out == wanted), "")


def compact(chosen: Sequence[str], *, unusable: Collection[str] = ()) -> tuple[str, ...]:
    """How to store a set: by the name of its preset where it is one, with the order in front if it is its own."""
    ids = expand(chosen)
    preset = preset_of(ids, unusable=unusable)
    if not preset:
        return ids
    usual = [name for name in PRESETS[preset] if name in ids]
    return (preset,) if list(ids) == usual else (*ids, preset)


def saved_sets(values: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """The user's own named sets, stored as ``name: block block``."""
    found = {}
    for value in values:
        name, colon, ids = value.rpartition(":")
        if colon and name.strip():
            found[name.strip()] = expand(ids.split())
    return found


def store_sets(sets: Mapping[str, Sequence[str]]) -> list[str]:
    return [f"{name}: {' '.join(ids)}".rstrip() for name, ids in sets.items()]


__all__ = [
    "AGENTS", "BACKGROUND", "BLOCKS", "BLOCK_IDS", "IMAGES", "KNOWLEDGE", "MCP", "MEMORY", "PLAN", "PRESETS", "SKILLS",
    "Block", "block", "block_of", "compact", "expand", "preset_of", "saved_sets", "store_sets",
]
