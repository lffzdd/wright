"""The slash commands of a session. Free of Rich, which a run without a terminal does not load."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..application.session.controls import unknown_command
from ..application.session.dispatch import GOAL_USAGE, SLASH_COMMANDS, SlashCommand
from ..application.settings.command import USAGE as SETTINGS_USAGE
from ..domain.model.mcp import mcp_prompt_usage
from .i18n import t
from .skill_text import localized_skills

# How /help orders the commands. Those not named here come last.
COMMAND_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("message", ("/ref", "/doc", "/attach", "/attachments", "/detach", "/send", "/voice")),
    ("work", ("/stop", "/stop-all", "/cancel", "/tasks", "/goal", "/loop", "/event")),
    ("result", ("/diff", "/rewind", "/history", "/copy", "/export")),
    ("agent", ("/model", "/effort", "/mode", "/permission", "/start", "/allow", "/work", "/blocks", "/mcp", "/hooks")),
    ("session", ("/status", "/context", "/compact", "/new", "/clear", "/resume", "/rename", "/close", "/env")),
)


def session_commands() -> tuple[SlashCommand, ...]:
    """Commands every terminal interface understands, in the interface language."""
    return (
        SlashCommand("/help", t("tui.command.help"), "/help"),
        SlashCommand("/status", t("tui.command.status"), "/status"),
        SlashCommand("/context", t("tui.command.context"), "/context"),
        SlashCommand("/diff", t("tui.command.diff"), "/diff [NUMBER|PATH|all]"),
        SlashCommand("/copy", t("tui.command.copy"), "/copy [N|all]"),
        SlashCommand("/export", t("tui.command.export"), "/export [PATH]"),
        SlashCommand("/history", t("tui.command.history"), "/history [all|N]"),
        SlashCommand("/compact", t("tui.command.compact"), "/compact [instructions]"),
        SlashCommand("/goal", t("tui.command.goal"), GOAL_USAGE),
        SlashCommand("/loop", t("tui.command.loop"), "/loop <interval|list|stop>"),
        SlashCommand("/event", t("tui.command.event"), "/event <name> [JSON]"),
        SlashCommand("/settings", t("tui.command.settings"), SETTINGS_USAGE),
        SlashCommand("/attach", t("tui.command.attach"), "/attach PATH..."),
        SlashCommand("/attachments", t("tui.command.attachments"), "/attachments"),
        SlashCommand("/detach", t("tui.command.detach"), "/detach INDEX|all"),
        SlashCommand("/send", t("tui.command.send"), "/send [prompt]"),
        SlashCommand("/new", t("tui.command.new"), "/new [local|worktree]"),
        SlashCommand("/clear", t("tui.command.clear"), "/clear"),
        SlashCommand("/resume", t("tui.command.resume"), "/resume [session_id]"),
        SlashCommand("/close", t("tui.command.close"), "/close"),
        SlashCommand("/stop", t("tui.command.stop"), "/stop"),
        SlashCommand("/stop-all", t("tui.command.stop_all"), "/stop-all"),
        SlashCommand("/tasks", t("tui.command.tasks"), "/tasks [stop NUMBER|all]"),
        SlashCommand("/cancel", t("tui.command.cancel"), "/cancel [NUMBER]"),
        SlashCommand("/rewind", t("tui.command.rewind"), "/rewind [NUMBER [files|chat]]"),
        SlashCommand("/model", t("tui.command.model"), "/model [name]"),
        SlashCommand("/effort", t("tui.command.effort"), "/effort [default|low|medium|high|xhigh|max]"),
        SlashCommand("/mode", t("tui.command.mode"), "/mode agent|plan|ask"),
        SlashCommand("/permission", t("tui.command.permission"), "/permission default|acceptEdits|auto|plan|bypass"),
        SlashCommand("/start", t("tui.command.start"), "/start [acceptEdits|auto|bypass]"),
        SlashCommand("/allow", t("tui.command.allow"), "/allow [write|remove] PATH"),
        SlashCommand("/work", t("tui.command.work"), "/work [NAME|default]"),
        SlashCommand("/blocks", t("tui.command.blocks"), "/blocks [bare|minimal|coding|all|default|+NAME|-NAME]"),
        SlashCommand("/mcp", t("tui.command.mcp"), "/mcp [on|off|reconnect|trust|distrust NAME]"),
        SlashCommand("/hooks", t("tui.command.hooks"), "/hooks [trust|distrust]"),
        SlashCommand("/ref", t("tui.command.ref"), "/ref PATH"),
        SlashCommand("/rename", t("tui.command.rename"), "/rename TITLE"),
        SlashCommand("/doc", t("tui.command.doc"), "/doc PATH"),
        SlashCommand("/env", t("tui.command.env"), "/env"),
        SlashCommand("/exit", t("tui.command.exit"), "/exit"),
        SlashCommand("/quit", t("tui.command.exit"), "/quit"),
    )


def terminal_commands() -> tuple[SlashCommand, ...]:
    """Those of a session, and what only a terminal can ask for."""
    return (*session_commands(), SlashCommand("/voice", t("tui.command.voice"), "/voice [retry]"),
            SlashCommand("/connect", t("tui.command.connect"), "/connect"),
            SlashCommand("/background", t("tui.command.background"), "/background"))


def unknown_session_command(text: str, service: Any) -> str:
    """The command at the start of ``text`` that this session does not have, or nothing."""
    skills = getattr(service, "skills", None)
    if not text.startswith("/") or not callable(skills):
        return ""
    return unknown_command(text, [
        *(command.name for command in session_commands()), *(f"/{skill['id']}" for skill in skills()),
        *(command.name for command in mcp_prompt_commands(getattr(service, "mcp_servers", list)())),
    ])


def skill_commands(
    skills: Iterable[Mapping[str, Any]], commands: tuple[SlashCommand, ...],
) -> tuple[SlashCommand, ...]:
    """Skills in use as ``/id``. A command of the same name wins, as it does on submit."""
    taken = {*SLASH_COMMANDS, *(command.name for command in commands)}
    return tuple(
        SlashCommand(f"/{skill['id']}", str(skill["description"]), f"/{skill['id']}")
        for skill in localized_skills(skills)
        if skill["enabled"] and f"/{skill['id']}" not in taken
    )


def mcp_prompt_commands(servers: Iterable[dict[str, Any]]) -> tuple[SlashCommand, ...]:
    """The prompts of the session's MCP servers."""
    return tuple(
        SlashCommand(prompt["command"], prompt["description"] or server["name"], mcp_prompt_usage(prompt))
        for server in servers for prompt in server.get("prompts") or ()
    )


__all__ = ["COMMAND_GROUPS", "mcp_prompt_commands", "session_commands", "skill_commands", "terminal_commands", "unknown_session_command"]
