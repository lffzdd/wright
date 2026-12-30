"""Assemble one Agent from already chosen tools, events, and capabilities.

This module wires collaborators. It is not the Agent run loop and does not
attach a renderer. Hosts that want a display subscribe one themselves.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from wright.application.permission.workflow import AuthorizationWorkflow

from ...domain.model.agent import AgentProfile, CapabilityCatalog, CapabilitySnapshot
from ...domain.model.mcp import mcp_tool_enabled
from ...domain.model.session import Session
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import READ_RESULT, SEARCH_TOOLS, SHELL
from ...domain.protocol import call_tool_only, encode_tools
from ..memory import MemoryManager
from ..permission.service import PermissionService
from ..session_runtime.events import SessionEvents
from ..tool_execution.capabilities import CapabilityAssembly
from ..tool_execution.dispatch import ToolDispatchService
from ..tool_execution.tool_search import (
    make_call_tool,
    make_tool_search_tool,
)
from .cancellation import CancellationToken
from .components import AgentComponents, PreparedTools
from .context import ContextBuilder, ContextCompactor
from .system_prompt import describe_environment, render_system_prompt

if TYPE_CHECKING:
    from .runner import Agent


def assemble_agent_components(
    *,
    session_state: Session,
    events: SessionEvents,
    prepared: PreparedTools,
    assembly: CapabilityAssembly,
    tool_timeout: float = 30,
    context_watermark: float = 0.75,
    keep_recent_tool_results: int = 3,
    permission_workflow: AuthorizationWorkflow | None = None,
    cancellation_check: Callable[[], bool] | None = None,
    allow_background_tasks: bool = True,
    lifecycle=None,
    execution_journal=None,
) -> AgentComponents:
    """Build the collaborators bound to one Agent and one execution scope."""
    cancellation = CancellationToken(cancellation_check)
    compactor = ContextCompactor(
        on_compact=events.on_context_compact,
        context_watermark=context_watermark,
        keep_recent_tool_results=keep_recent_tool_results,
    )
    context_builder = ContextBuilder(compactor)
    tool_dispatcher = ToolDispatchService(
        {tool.name: tool for tool in prepared.tools},
        assembly,
        tool_timeout=tool_timeout,
        on_command_output=events.on_command_output,
        on_tool_output=events.on_tool_output,
        on_progress=events.on_agent_event,
        permission_workflow=permission_workflow,
        session=session_state,
        cancellation_check=cancellation.is_cancelled,
        allow_background_tasks=(
            allow_background_tasks and prepared.profile.allow_background_tasks
        ),
        lifecycle=lifecycle,
        capability_snapshot=prepared.capabilities,
        execution_journal=execution_journal,
    )
    return AgentComponents(cancellation, context_builder, tool_dispatcher)


def shell_searches(session: Session) -> bool:
    """Whether commands do for finding files and text, as in Claude Code and Codex.

    Outside the sandbox no command runs without a question, and Windows has neither ``rg`` nor ``grep``.
    """
    return session.execution_mode == "sandbox" and sys.platform != "win32"


def prepare_model_tools(
    session: Session,
    tools: list[Tool],
    profile: AgentProfile | None = None,
) -> PreparedTools:
    """Apply the profile's switches to already chosen tools and attach the deferred-tool catalog."""
    if shell_searches(session) and any(tool.name == SHELL for tool in tools):
        tools = [tool for tool in tools if tool.name not in SEARCH_TOOLS]
    catalog = CapabilityCatalog(tools)
    resolved = profile or AgentProfile(
        "root",
        allow_interaction=True,
        allow_background_tasks=True,
        allow_delegation=True,
    )
    capabilities = catalog.snapshot(resolved)
    runtime_tools = [
        tool for tool in capabilities.tools
        if (resolved.allow_interaction or not tool.requires_user_interaction)
        and (resolved.allow_delegation or tool.name != "spawn_agent")
    ]
    if any(tool.expose_to_model and tool.defer_to_model for tool in runtime_tools):
        runtime_tools.append(make_tool_search_tool(
            runtime_tools,
            lambda name: mcp_tool_enabled(name, session.disabled_mcp_servers),
        ))
        # call_tool exists only for deferred tools that got no stub.
        if call_tool_only(runtime_tools):
            runtime_tools.append(make_call_tool())
    capabilities = CapabilitySnapshot(resolved, tuple(runtime_tools))
    offered = runtime_tools if getattr(session, "left_out_results", ()) else [
        tool for tool in runtime_tools if tool.name != READ_RESULT  # there is nothing to read yet
    ]
    schemas, names = encode_tools(offered)
    return PreparedTools(resolved, capabilities, runtime_tools, schemas, names)


def ensure_system_prompt(
    session: Session,
    prepared: PreparedTools,
    memory: MemoryManager | None,
    role_instruction: str = "",
    project_instructions: str = "",
    *,
    permissions: PermissionService,
) -> None:
    """Store the first system prompt as history; requests render a fresh one."""
    if session.message_records:
        return
    session.append_message({
        "role": "system",
        "content": render_system_prompt(
            prepared, memory, role_instruction, project_instructions,
            environment=describe_environment(
                session.workspace_dir, temporary=permissions.temporary_folder(session), folders=permissions.added_folders(session),
            ),
        ),
    })


def bind_root_checkpoint(agent: Agent) -> None:
    """Persist the root control plane. Child tasks checkpoint through their parent."""
    agent.attach_root_checkpoint()


