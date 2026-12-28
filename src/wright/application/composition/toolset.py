"""Every tool a session's main agent could have, whatever its blocks are.

A session is assembled from this list, and the settings page weighs the same one.
"""

from __future__ import annotations

import sys
from collections.abc import Collection, Iterable
from pathlib import Path

from ...domain.gateway.skills import ISkillCatalog
from ...domain.model.blocks import block_of
from ...domain.model.settings import WrightSettings
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import (
    BROWSER_OPEN,
    FILE_CHANGE_TOOLS,
    SHELL,
    names_tool,
)
from ...infrastructure.browser import why_unavailable
from ...infrastructure.tools import tools as base_tools
from ...infrastructure.tools.browser_tools import browser_tools
from ...infrastructure.tools.human_input import ask_user_tool
from ...infrastructure.tools.loop_tools import manage_loop_tool
from ...infrastructure.tools.publish_tools import publish_tools
from ...infrastructure.tools.review_tools import report_findings_tool
from ...infrastructure.tools.skill_tools import resident_skill_tools
from ...infrastructure.tools.web_search import optional_web_search_tools
from .capabilities import optional_code_lookup
from .memory_assembly import memory_tools

GENERAL = "general"


def has_browser(mode: str) -> bool:
    """Whether a session of this kind gets a browser on this system."""
    return mode != GENERAL and sys.platform != "win32"


def shared_tools(mode: str, settings: WrightSettings, workspace_dir: Path, image_tool: Tool) -> list[Tool]:
    """What subagents and scheduled runs start from too, without MCP servers and the knowledge base."""
    tools = [*base_tools, *optional_web_search_tools(provider=settings.tools.web_search), image_tool]
    if mode == GENERAL:
        coding_only = FILE_CHANGE_TOOLS | {SHELL}
        tools = [tool for tool in tools if tool.name not in coding_only]
    else:
        tools += optional_code_lookup(workspace_dir)
    return [tool for tool in tools if not any(names_tool(off, tool.name) for off in settings.tools.disabled)]


def why_off(tool_name: str, disabled: Collection[str]) -> str:
    """The switch that takes a tool away: its own, or that of the tool it cannot do without."""
    if block_of(tool_name) == "browser" and BROWSER_OPEN in disabled:
        return BROWSER_OPEN
    return next((off for off in disabled if off != tool_name and names_tool(off, tool_name)), tool_name)


def main_agent_tools(
    delegating: Iterable[Tool], *, mode: str, disabled: Collection[str], browser, memory, skills: ISkillCatalog,
) -> list[Tool]:
    """``delegating``: the shared tools with those that start subagents and schedules."""
    tools = [
        *delegating,
        ask_user_tool,
        manage_loop_tool,
        report_findings_tool,
        # 推送和拉取请求每次都要问人，所以也只给主 Agent。
        *(publish_tools if mode != GENERAL else ()),
        # Without the one that opens a page the others have nothing to work on.
        *(browser_tools(browser, unavailable=why_unavailable()) if browser is not None and BROWSER_OPEN not in disabled else ()),
        *memory_tools(memory),
        # 注册与 schema 暴露分开：加载器常驻注册，有技能时才出现在当轮 schema 和目录里。
        *resident_skill_tools(skills),
    ]
    return [tool for tool in tools if tool.name not in disabled]


__all__ = ["has_browser", "main_agent_tools", "shared_tools", "why_off"]
