"""The blocks an agent is put together from.

A block is a whole ability: its tools, what the system prompt says about them and the work it does in the
background. What no block claims is always there: only the few tools Wright adds by itself, such as
``tool_search``. Permissions, the sandbox and the check of what leaves the machine are not blocks.

Reading, editing, commands and the project's instructions became blocks later than the others. A stored set from
before does not name them and still means to have them, so sets are stored with ``bare`` in front where one is missing.
The instructions of a work or of the default became one later still: they are on unless a stored set says ``no-instructions``.
The names in ``RETIRED`` were blocks once. Sets from then may hold them; they mean nothing now.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from .mcp import MCP_TOOL_PREFIX, mcp_server_of

INSTRUCTIONS = "instructions"
READING = "read"
EDITING = "edit"
COMMANDS = "shell"
PROJECT = "project"
MEMORY = "memory"
SKILLS = "skills"
KNOWLEDGE = "knowledge"
AGENTS = "agents"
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


# In the order the board shows them: what most agents have, then what costs most.
BLOCKS: tuple[Block, ...] = (
    # Only words: what the agent is for and how it works, which its work or the default says.
    _block(INSTRUCTIONS, "basic"),
    _block(READING, "code", "read", "grep"),
    _block(EDITING, "code", "edit", "write"),
    _block(COMMANDS, "code", "shell", "shell_output", "shell_kill"),
    _block(PROJECT, "knowledge"),
    _block(MEMORY, "knowledge", "memory_write", "memory_search", "memory_read", "memory_update", "memory_forget",
           "memory_space", switch="memory.enabled"),
    _block(AGENTS, "teamwork", "spawn_agent", "message_agent", "merge_agent", "wait_agent", "cancel_agent"),
    _block("browser", "online", "browser_open", "browser_read", "browser_act", "browser_screenshot", "browser_eval"),
    _block(PLAN, "code", "update_plan"),
    _block("files", "code", "glob", "notebook_edit", "code_lookup"),
    _block(SKILLS, "knowledge", "load_skill"),
    _block("web", "online", "web_fetch", "web_search"),
    _block("git", "code", "git_push", "create_pull_request", "report_findings"),
    _block("ask", "teamwork", "ask_user"),
    _block("schedule", "teamwork", "create_schedule", "update_schedule", "list_schedules",
           "cancel_schedule"),
    _block(KNOWLEDGE, "knowledge", "knowledge_search", switch="knowledge.enabled"),
    _block(IMAGES, "online", "generate_image"),
    _block(MCP, "online"),
)
BLOCK_IDS: tuple[str, ...] = tuple(block.id for block in BLOCKS)
_BY_ID: Mapping[str, Block] = {block.id: block for block in BLOCKS}
_BY_TOOL: Mapping[str, str] = {tool: block.id for block in BLOCKS for tool in block.tools}

# Sets with a name. ``all`` also takes in the blocks of later versions.
BARE = "bare"
# Stands in a stored set only.
NO_INSTRUCTIONS = "no-instructions"
# How to go about changing code, which the instructions of each work say now, and commands in the background, which
# come with commands.
RETIRED = frozenset({"habits", "no-habits", "background"})
BASICS = (READING, EDITING, COMMANDS)
# What a stored set has without saying so.
IMPLIED = (*BASICS, PROJECT)
PRESETS: Mapping[str, tuple[str, ...]] = {
    BARE: (INSTRUCTIONS,),
    "minimal": (INSTRUCTIONS, *IMPLIED),
    "coding": (INSTRUCTIONS, *IMPLIED, AGENTS, PLAN, "files", SKILLS, "web", "git", "ask", MCP),
    "all": BLOCK_IDS,
}


def block(block_id: str) -> Block:
    return _BY_ID[block_id]


def block_of(tool_name: str) -> str:
    """The block a tool belongs to; empty for one that is always there."""
    if tool_name.startswith(MCP_TOOL_PREFIX):
        return MCP
    return _BY_TOOL.get(tool_name, "")


def group_of(tool_name: str) -> tuple[str, str]:
    """Where a tool is listed that is only looked up: its block or its server, and its name there."""
    server = mcp_server_of(tool_name)
    if server is None:
        return block_of(tool_name) or "other", tool_name
    return server, tool_name[len(f"{MCP_TOOL_PREFIX}{server}__"):]


def expand(values: Iterable[str]) -> tuple[str, ...]:
    """The block ids a list of ids and preset names stands for, in its order. Unknown names are left out."""
    chosen: dict[str, None] = {}
    for value in values:
        for name in PRESETS.get(value, (value,)):
            if name in _BY_ID:
                chosen.setdefault(name)
    return tuple(chosen)


def from_stored(values: Iterable[str]) -> tuple[str, ...]:
    """The blocks of a set from a file or typed by hand, which has the ``IMPLIED`` ones unless it starts from ``bare``."""
    given = tuple(values)
    if BARE in given:
        return from_named(given)
    chosen = expand(given)
    if NO_INSTRUCTIONS in given:
        usual, chosen = IMPLIED, tuple(name for name in chosen if name != INSTRUCTIONS)
    else:
        usual = (INSTRUCTIONS, *IMPLIED)
    return (*(name for name in usual if name not in chosen), *chosen)


def from_named(values: Iterable[str]) -> tuple[str, ...]:
    """The blocks of a set that names each one, such as that of a work. Only the instructions are there without being named."""
    given = tuple(values)
    chosen = expand(name for name in given if name != BARE)
    if NO_INSTRUCTIONS in given:
        return tuple(name for name in chosen if name != INSTRUCTIONS)
    return chosen if INSTRUCTIONS in chosen else (INSTRUCTIONS, *chosen)


def named(chosen: Iterable[str]) -> tuple[str, ...]:
    """The other way round: ``from_named`` gives exactly these blocks again."""
    ids = expand(chosen)
    return ids if INSTRUCTIONS in ids else (*ids, NO_INSTRUCTIONS)


def stored(chosen: Iterable[str]) -> tuple[str, ...]:
    """The other way round: ``from_stored`` gives exactly these blocks again."""
    ids = named(chosen)
    return ids if set(IMPLIED) <= set(ids) else (BARE, *ids)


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
        return stored(ids)
    usual = [name for name in PRESETS[preset] if name in ids]
    return (preset,) if list(ids) == usual else (*ids, preset)


@dataclass(frozen=True)
class BlockPlace:
    """What stands in one place of the page: a block, or a group of them that moves as one. It says nothing about
    which are on, and is the same for every work."""

    # Only a group has one. One that starts with "@" is shown in the language of the page; without any it goes by
    # its blocks.
    name: str
    blocks: tuple[str, ...]


BlockLayout = tuple[tuple[BlockPlace, ...], ...]

# As ``tools.block_layout`` stores it: the column, and the blocks there from top to bottom.
DEFAULT_LAYOUT = (
    "1/@files: read edit files", "1/shell", "1/git",
    "2/@knowledge: project memory knowledge", "2/skills",
    "3/@online: web browser", "3/mcp", "3/images",
    "4/instructions", "4/plan", "4/ask", "4/agents", "4/schedule",
)
LAYOUT_COLUMNS = 4
MAX_GROUP_NAME_CHARS = 40


def read_layout(values: Iterable[str]) -> BlockLayout:
    """What is stored, as far as it makes sense, with every block exactly once. One that is not in it, such as a
    new one, goes below the shortest column."""
    taken: set[str] = set()
    columns: list[list[BlockPlace]] = [[] for _ in range(LAYOUT_COLUMNS)]
    for value in values:
        column, _, rest = value.partition("/")
        name, _, ids = rest.rpartition(":")
        blocks = tuple(item for item in dict.fromkeys(ids.split()) if item in _BY_ID and item not in taken)
        if not blocks or column not in {str(number + 1) for number in range(LAYOUT_COLUMNS)}:
            continue
        taken.update(blocks)
        kept = " ".join(name.split())[:MAX_GROUP_NAME_CHARS] if len(blocks) > 1 else ""
        columns[int(column) - 1].append(BlockPlace(kept, blocks))
    for name in BLOCK_IDS:
        if name not in taken:
            min(columns, key=lambda places: sum(len(place.blocks) for place in places)).append(BlockPlace("", (name,)))
    return tuple(tuple(places) for places in columns)


def written_layout(columns: Iterable[Iterable[BlockPlace]]) -> tuple[str, ...]:
    return tuple(
        f"{number}/{place.name}: {' '.join(place.blocks)}" if len(place.blocks) > 1 else f"{number}/{' '.join(place.blocks)}"
        for number, places in enumerate(columns, 1) for place in places
    )


def saved_sets(values: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """Named sets from before they were works, stored as ``name: block block``."""
    found = {}
    for value in values:
        name, colon, ids = value.rpartition(":")
        if colon and name.strip():
            found[name.strip()] = from_stored(ids.split())
    return found


__all__ = [
    "AGENTS", "BARE", "BASICS", "BLOCKS", "BLOCK_IDS", "COMMANDS", "DEFAULT_LAYOUT", "EDITING", "IMAGES", "IMPLIED",
    "INSTRUCTIONS", "KNOWLEDGE", "LAYOUT_COLUMNS", "MAX_GROUP_NAME_CHARS", "MCP", "MEMORY", "PLAN", "PRESETS", "PROJECT", "READING", "RETIRED", "SKILLS", "Block",
    "BlockLayout", "BlockPlace", "block", "block_of", "compact", "expand", "from_named", "from_stored", "named", "preset_of",
    "read_layout", "saved_sets", "stored", "written_layout",
]
