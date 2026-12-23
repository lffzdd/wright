from __future__ import annotations

from . import (
    command,
    file,
    human_input,
    knowledge,
    loop_tools,
    mcp_client,
    skill_tools,
    web_tools,
)
from .command import (
    describe_execute_command_access,
    execute_command,
    execute_command_tool,
    is_execute_command_concurrency_safe,
)
from .file import (
    edit_file_tool,
    file_tools,
    glob_tool,
    grep_tool,
    list_directory_tool,
    notebook_edit_tool,
    read_file_tool,
    write_file_tool,
)
from .human_input import ask_user, ask_user_tool
from .plan_tools import plan_tools
from .publish_tools import create_pull_request_tool, git_push_tool, publish_tools
from .web_fetch import web_fetch_tool
from .web_tools import http_request_tool

# Product tools stay on every request. Schedules, episodes, loops, and MCP
# catalogs pay one discovery round-trip through tool_search; skills do not
# (load_skill is resident and the catalog rides on each request). web_search is
# added by composition only when a search provider is configured.
tools = [
    list_directory_tool,
    glob_tool,
    grep_tool,
    read_file_tool,
    write_file_tool,
    edit_file_tool,
    notebook_edit_tool,
    execute_command_tool,
    *plan_tools,
    web_fetch_tool,
    http_request_tool,
]

__all__ = [
    "ask_user",
    "ask_user_tool",
    "command",
    "create_pull_request_tool",
    "describe_execute_command_access",
    "edit_file_tool",
    "execute_command",
    "execute_command_tool",
    "file",
    "file_tools",
    "git_push_tool",
    "glob_tool",
    "grep_tool",
    "http_request_tool",
    "human_input",
    "is_execute_command_concurrency_safe",
    "knowledge",
    "list_directory_tool",
    "loop_tools",
    "mcp_client",
    "notebook_edit_tool",
    "plan_tools",
    "publish_tools",
    "read_file_tool",
    "skill_tools",
    "tools",
    "web_fetch_tool",
    "web_tools",
    "write_file_tool",
]
