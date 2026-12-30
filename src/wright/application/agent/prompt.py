"""Prompt and reminder management during Agent run turns."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ...domain.model.mcp import mcp_server_of
from ...domain.model.tool_names import READ_RESULT
from ..memory.prompt import write_confirmation_reminder
from ..planning.prompt import plan_prompt_block
from ..skills import SKILL_LOADER_NAME, catalog_section
from ..workspace.modes import mode_notice
from .compact_carry import names_earlier_results

if TYPE_CHECKING:
    from ...domain.gateway.skills import ISkillCatalog
    from ...domain.model.session import Session
    from ...domain.model.tool_definition import Tool
    from .components import ToolSource


class AgentPromptManager:
    """Request-scoped reminders, and the skill catalog this agent was started with."""

    def __init__(
        self,
        session_state: Session,
        skills: ISkillCatalog | None = None,
        schema_tools: Sequence[Tool] = (),
        tool_source: ToolSource | None = None,
    ) -> None:
        self.session_state = session_state
        self.skills = skills
        self.schema_tools = schema_tools
        self.tool_source = tool_source
        self._catalog: list | None = None

    def plan_reminder(self) -> tuple[str, bool]:
        """The current plan, empty without one, and whether an earlier turn left it. ``place_reminders`` decides which requests need it."""
        # 计划字段由模型工具调用产生，最终也可能来自不可信用户文本；以 user role 发送，
        # 并由 plan_prompt_block 的 JSON 数据边界明确它不具备指令权限。
        manager = self.session_state.plan_manager
        return plan_prompt_block(manager), bool(manager.snapshot().get("carried"))

    def catalog_snapshot(self) -> list:
        """Skills offered to the model, read once and kept for this agent.

        Keeping it fixed keeps the system prompt and the tool list the same on
        every request, so the provider's cache holds. load_skill still checks
        the live catalog, so a skill removed or turned off later is refused.
        """
        if self._catalog is None:
            self._catalog = list(self.skills.list_metas()) if self.skills is not None else []
        return self._catalog

    def skill_loader_exposed(self, tools: Sequence[Tool] | None = None) -> bool:
        """True when this session both lists skills and can call load_skill, with ``tools`` or with those it has."""
        if self.skills is None or not self.catalog_snapshot():
            return False
        tool = next(
            (item for item in (self.schema_tools if tools is None else tools) if item.name == SKILL_LOADER_NAME),
            None,
        )
        # A deferred loader would never be in the schema list.
        return tool is not None and tool.expose_to_model and not tool.defer_to_model

    def reads_results(self) -> bool:
        """True when the agent has the tool that reads results it is no longer sent."""
        return any(tool.name == READ_RESULT for tool in self.schema_tools)

    def names_results(self) -> bool:
        """True when requests name results to read whatever is folded: after a long pause or a summary."""
        return bool(self.session_state.left_out_results) or names_earlier_results(self.session_state)

    def visible_schema_tools(self, *, folded: bool = False) -> list[Tool]:
        """Schema snapshot for this request. Hides the loader when no skills exist,
        and what reads results that are no longer sent while there are none. ``folded``: some are folded.

        Neither the interaction mode nor the MCP server switches filter this
        list: either would change ``tools`` and invalidate the whole prompt
        cache. The dispatcher refuses blocked tools, and ``mode_reminder`` and
        ``mcp_reminder`` tell the model in a reminder.
        """
        hidden = {
            *(() if self.skill_loader_exposed() else (SKILL_LOADER_NAME,)),
            *(() if folded or self.names_results() else (READ_RESULT,)),
        }
        return [tool for tool in self.schema_tools if tool.name not in hidden]

    def skill_catalog_section(self, tools: Sequence[Tool] | None = None) -> str:
        """The system prompt's skill section; empty when the loader is not offered."""
        if not self.skill_loader_exposed(tools):
            return ""
        return catalog_section(self.catalog_snapshot())

    def mode_reminder(self) -> dict | None:
        notice = mode_notice(self.session_state)
        return {"role": "user", "content": notice} if notice else None

    def mcp_reminder(self) -> dict | None:
        disabled = dict.fromkeys(self.session_state.disabled_mcp_servers)
        servers = {mcp_server_of(tool.name, disabled) for tool in self.schema_tools}
        off = [name for name in disabled if name in servers]
        if not off:
            return None
        return {
            "role": "user",
            "content": (
                "<mcp-servers-off>Turned off for this conversation: "
                + ", ".join(off)
                + ". Their tools (mcp__<server>__*) are refused; do not call them."
                "</mcp-servers-off>"
            ),
        }

    def mcp_unavailable_reminder(self) -> dict | None:
        """Why a configured server's tools are missing, so the model says so instead of guessing.

        Only names from the user's configuration and Wright's own words: error
        texts come from the server and stay out of the request.
        """
        missing = self.tool_source.unavailable() if self.tool_source is not None else []
        if not missing:
            return None
        words = {"connecting": "is still connecting", "auth_required": "needs sign-in", "failed": "failed to connect",
                 "untrusted": "comes with this repository and waits for the user's approval with /mcp trust"}
        listing = "; ".join(f'"{name}" {words.get(status, status)}' for name, status in missing)
        return {
            "role": "user",
            "content": (
                f"<mcp-servers-unavailable>MCP servers without usable tools right now: {listing}. Servers not named here work. "
                "Only if the task needs one of these, tell the user; /mcp shows the reason.</mcp-servers-unavailable>"
            ),
        }

    def ephemeral_reminders(self) -> list[dict]:
        """What holds right now, for this request. Nothing here is appended to the transcript."""
        reminders: list[dict] = []
        if any(tool.name == "memory_write" for tool in self.schema_tools):
            confirmation = write_confirmation_reminder(self.session_state)
            if confirmation:
                reminders.append({"role": "user", "content": confirmation})
        # Last, so the newest constraints sit right before the model's reply.
        mcp = self.mcp_reminder()
        if mcp is not None:
            reminders.append(mcp)
        unavailable = self.mcp_unavailable_reminder()
        if unavailable is not None:
            reminders.append(unavailable)
        mode = self.mode_reminder()
        if mode is not None:
            reminders.append(mode)
        return reminders
