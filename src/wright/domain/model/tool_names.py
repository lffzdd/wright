"""Canonical names of built-in tools and the names they replaced.

Older sessions, permission files, hook matchers and skills may still carry a
legacy name. Every input boundary maps it through ``canonical_tool_name``;
only canonical names are emitted. Matching code compares canonical names, so a
legacy rule keeps exactly the scope it had and never silently stops applying.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

READ = "read"
WRITE = "write"
EDIT = "edit"
NOTEBOOK_EDIT = "notebook_edit"
CODE_LOOKUP = "code_lookup"
SHELL = "shell"
# Left out where commands do the same: they cost tokens in every request.
SEARCH_TOOLS = frozenset({"glob", "grep"})
WEB_FETCH = "web_fetch"
WEB_SEARCH = "web_search"
# The fixed wrapper that runs deferred tools past the stub limit: call_tool(name, arguments).
CALL_TOOL = "call_tool"
TOOL_SEARCH = "tool_search"
UPDATE_PLAN = "update_plan"
SPAWN_AGENT = "spawn_agent"
MESSAGE_AGENT = "message_agent"
MERGE_AGENT = "merge_agent"
GIT_PUSH = "git_push"
CREATE_PULL_REQUEST = "create_pull_request"
BROWSER_OPEN = "browser_open"
SUBMIT_RESULT = "submit_result"
REPORT_FINDINGS = "report_findings"
SUGGEST_BLOCKS = "suggest_blocks"
SUGGEST_INSTRUCTIONS = "suggest_instructions"
GENERATE_IMAGE = "generate_image"
KNOWLEDGE_SEARCH = "knowledge_search"
READ_RESULT = "read_result"

LEGACY_TOOL_NAMES: dict[str, str] = {
    "read_file": READ,
    "write_file": WRITE,
    "edit_file": EDIT,
    "list_directory": "glob",
    "ls": "glob",
    "execute_command": SHELL,
    "get_command": "shell_output",
    "wait_command": "shell_output",
    "terminate_command": "shell_kill",
    # Each took the same ids as the tool that does its work now.
    "list_commands": "shell_output",
    "get_agent": "wait_agent",
    "get_schedule": "list_schedules",
    "list_schedule_runs": "list_schedules",
    "get_schedule_run": "list_schedules",
    "wait_schedule_run": "list_schedules",
}

# Every tool Wright itself has, whether or not a session offers it. A permission rule for
# another name never applies, and the person is told so.
BUILTIN_TOOL_NAMES = frozenset({
    "ask_user", "browser_act", "browser_eval", "browser_open", "browser_read", "browser_screenshot", "call_tool", "code_lookup", "cancel_agent", "cancel_schedule",
    "create_pull_request", "create_schedule", "edit", "generate_image", "git_push", "glob", "grep", "knowledge_search",
    "list_schedules", "load_skill", "memory_forget",
    "memory_read", "memory_search", "memory_space", "memory_update", "memory_write", "merge_agent", "message_agent", "notebook_edit", "read", "read_result",
    "report_findings", "shell", "shell_kill", "shell_output", "spawn_agent", "submit_result", "suggest_blocks", "suggest_instructions", "tool_search", "update_plan", "update_schedule",
    "wait_agent", "web_fetch", "web_search", "write",
})

# Tools that Wright no longer has. A rule for one is no mistake, there is just nothing left for it to do.
RETIRED_TOOL_NAMES = frozenset({
    "http_request", "get_agent_tree", "pause_schedule", "resume_schedule", "cancel_schedule_run",
    "commitment_create", "commitment_update", "manage_loop",
})

# What does the work of a retired tool now, and more. A rule that forbids or asks for the old one holds for it;
# one that allows the old one does not, since it would allow more than the person said.
WIDER_TOOL_NAMES = {
    "pause_schedule": "update_schedule",
    "resume_schedule": "update_schedule",
    "cancel_schedule_run": "cancel_schedule",
    "commitment_create": "create_schedule",
    "commitment_update": "update_schedule",
    "manage_loop": "create_schedule",
}

# The tools that have subagents work, or take over what they did.
AGENT_WORK_TOOLS = frozenset({SPAWN_AGENT, MESSAGE_AGENT, MERGE_AGENT})

# The tools that change one file, which their ``file`` argument names.
FILE_CHANGE_TOOLS = frozenset({EDIT, WRITE, NOTEBOOK_EDIT})

# The tools that leave the files of the project alone, whatever they are asked. A new tool belongs here only
# when that is certain: an agent with none but these works beside others in the same directory.
FILE_SAFE_TOOLS = frozenset({
    "ask_user", "browser_act", "browser_eval", BROWSER_OPEN, "browser_read", "browser_screenshot", CALL_TOOL,
    CODE_LOOKUP, GENERATE_IMAGE, "glob", "grep",
    KNOWLEDGE_SEARCH, "load_skill", "memory_forget", "memory_read", "memory_search", "memory_space",
    "memory_update", "memory_write", READ, READ_RESULT, REPORT_FINDINGS, SUGGEST_BLOCKS, SUGGEST_INSTRUCTIONS, TOOL_SEARCH,
    UPDATE_PLAN, WEB_FETCH, "web_search",
    # They only plan work. What is planned waits for the directory itself, as far as it needs it.
    "cancel_schedule", "create_schedule", "list_schedules", "update_schedule",
})


def names_tool(chosen: str, tool_name: str) -> bool:
    """Whether a rule or switch for ``chosen`` holds for this tool: what is said of edit holds for notebooks too."""
    return chosen == tool_name or (chosen == EDIT and tool_name == NOTEBOOK_EDIT)


def canonical_tool_name(name: str) -> str:
    """Return the current name for ``name``; unknown names pass through."""
    return LEGACY_TOOL_NAMES.get(name, name)


def called_tool(name: str, arguments: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The tool a recorded call ran and its arguments: ``call_tool(name, arguments)`` stands for the tool it names."""
    inner = arguments.get("name")
    if name != CALL_TOOL or not isinstance(inner, str) or not inner.strip():
        return name, dict(arguments)
    given = arguments.get("arguments")
    return canonical_tool_name(inner.strip()), dict(given) if isinstance(given, Mapping) else {}


def call_line(function: Mapping[str, Any]) -> tuple[str, str]:
    """The tool of a recorded call and what it was about, such as the command."""
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    name, arguments = called_tool(str(function.get("name") or ""), arguments if isinstance(arguments, dict) else {})
    said = arguments.get("command") or next((value for value in arguments.values() if isinstance(value, str)), "")
    return name, str(said)


def legacy_tool_names(name: str) -> tuple[str, ...]:
    """Legacy names that now resolve to canonical ``name``."""
    return tuple(old for old, new in LEGACY_TOOL_NAMES.items() if new == name)


def api_tool_name(name: str) -> str:
    """The name a provider is given for a tool; one it would not take gets a safe one."""
    if re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
        return name
    prefix = re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:43]
    return f"{prefix}_{hashlib.sha256(name.encode()).hexdigest()[:20]}"


__all__ = [
    "BROWSER_OPEN",
    "BUILTIN_TOOL_NAMES",
    "CREATE_PULL_REQUEST",
    "EDIT",
    "FILE_CHANGE_TOOLS",
    "FILE_SAFE_TOOLS",
    "GENERATE_IMAGE",
    "GIT_PUSH",
    "KNOWLEDGE_SEARCH",
    "LEGACY_TOOL_NAMES",
    "NOTEBOOK_EDIT",
    "READ",
    "READ_RESULT",
    "REPORT_FINDINGS",
    "RETIRED_TOOL_NAMES",
    "SEARCH_TOOLS",
    "SHELL",
    "SUBMIT_RESULT",
    "SUGGEST_BLOCKS",
    "SUGGEST_INSTRUCTIONS",
    "WIDER_TOOL_NAMES",
    "WRITE",
    "api_tool_name",
    "call_line",
    "called_tool",
    "canonical_tool_name",
    "legacy_tool_names",
    "names_tool",
]
