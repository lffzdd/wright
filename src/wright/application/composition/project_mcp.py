"""MCP servers that a repository brings along, and the user's answer to each.

They run programs of the repository's choice, so opening a project does not
start them. One that was not approved is listed in the session, where it can be
approved and connected at once.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ...core.paths import (
    project_mcp_config_path,
    shared_mcp_config_path,
    user_mcp_config_path,
)
from ...domain.model.mcp import mcp_entry_summary
from ...infrastructure.config.mcp_config_store import JsonMcpConfigStore
from ...infrastructure.config.mcp_trust import JsonMcpTrust
from ...infrastructure.tools.mcp_client import (
    McpManager,
    McpServerConfig,
    load_mcp_configs,
)


class ProjectMcp:
    def __init__(self, workspace: Path, project_root: Path, *, trust_all: bool) -> None:
        # A worktree has its own copy of the files; the answers are the project's.
        self._trust = JsonMcpTrust(project_root)
        self._entries: dict[str, object] = {}
        self.manager: McpManager | None = None
        user = {config.name: config for config in load_mcp_configs([user_mcp_config_path()])}
        found = load_mcp_configs(
            [shared_mcp_config_path(workspace), project_mcp_config_path(workspace)], include_disabled=True,
        )
        if found:
            self._entries = JsonMcpConfigStore(workspace).readable_servers("project")
        waiting: list[McpServerConfig] = []
        for config in found:
            entry = self._entries.get(config.name)
            answer = self._trust.answer(config.name, entry)
            if answer is None and trust_all:
                answer = True
            if answer:
                user[config.name] = config
            elif config.enabled and config.name not in user:
                waiting.append(replace(
                    config, approval="unasked" if answer is None else "rejected",
                    summary="" if config.problem else mcp_entry_summary(entry),
                ))
        self.usable = [config for config in user.values() if config.enabled]
        self.waiting = waiting

    def unanswered(self) -> list[str]:
        return [config.name for config in self.waiting if config.approval == "unasked" and not config.problem]

    def decide(self, name: str, approved: bool) -> None:
        """Remember the answer for the entry as this session read it; an approved server connects now."""
        assert self.manager is not None
        self._trust.decide(name, self._entries[name], approved)
        self.manager.decide(name, approved)


__all__ = ["ProjectMcp"]
