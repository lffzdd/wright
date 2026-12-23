"""Slash commands and session controls as the terminal interfaces describe them."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..application.session.controls import ControlAction
from ..application.session.dispatch import SlashCommand, slash_command_matches
from ..application.settings.command import USAGE as SETTINGS_USAGE
from .i18n import effort_notice, t


def session_commands() -> tuple[SlashCommand, ...]:
    """Commands every terminal interface understands, in the interface language."""
    return (
        SlashCommand("/help", t("tui.command.help"), "/help"),
        SlashCommand("/status", t("tui.command.status"), "/status"),
        SlashCommand("/history", t("tui.command.history"), "/history [all|N]"),
        SlashCommand("/compact", t("tui.command.compact"), "/compact [instructions]"),
        SlashCommand("/loop", t("tui.command.loop"), "/loop <interval|list|stop>"),
        SlashCommand("/event", t("tui.command.event"), "/event <name> [JSON]"),
        SlashCommand("/settings", t("tui.command.settings"), SETTINGS_USAGE),
        SlashCommand("/attach", t("tui.command.attach"), "/attach PATH..."),
        SlashCommand("/attachments", t("tui.command.attachments"), "/attachments"),
        SlashCommand("/detach", t("tui.command.detach"), "/detach INDEX|all"),
        SlashCommand("/send", t("tui.command.send"), "/send [prompt]"),
        SlashCommand("/new", t("tui.command.new"), "/new [local|worktree]"),
        SlashCommand("/resume", t("tui.command.resume"), "/resume [session_id]"),
        SlashCommand("/close", t("tui.command.close"), "/close"),
        SlashCommand("/stop", t("tui.command.stop"), "/stop"),
        SlashCommand("/stop-all", t("tui.command.stop_all"), "/stop-all"),
        SlashCommand("/cancel", t("tui.command.cancel"), "/cancel [NUMBER]"),
        SlashCommand("/model", t("tui.command.model"), "/model [name]"),
        SlashCommand("/effort", t("tui.command.effort"), "/effort [default|low|medium|high|max]"),
        SlashCommand("/mode", t("tui.command.mode"), "/mode agent|plan|ask"),
        SlashCommand("/permission", t("tui.command.permission"), "/permission default|acceptEdits|auto|plan|bypass"),
        SlashCommand("/mcp", t("tui.command.mcp"), "/mcp [on|off|reconnect NAME]"),
        SlashCommand("/ref", t("tui.command.ref"), "/ref PATH"),
        SlashCommand("/doc", t("tui.command.doc"), "/doc PATH"),
        SlashCommand("/env", t("tui.command.env"), "/env"),
        SlashCommand("/exit", t("tui.command.exit"), "/exit"),
        SlashCommand("/quit", t("tui.command.exit"), "/quit"),
    )


def help_text(commands: Iterable[SlashCommand]) -> str:
    lines = [t("tui.help.header") + ":"]
    lines.extend(f"  {command.usage:<28} {command.description}" for command in slash_command_matches("/", tuple(commands)))
    return "\n".join(lines)


def control_text(action: ControlAction, result: dict[str, Any], summary: dict[str, Any]) -> str:
    """What a control did, or shows. Empty when the interface has its own way to show it."""
    if action.name == "status":
        return _status_text(summary, result.get("subagents") or [])
    if action.name in {"permission", "mode"}:
        mode = str(result.get(f"{'permission' if action.name == 'permission' else 'interaction'}_mode") or "")
        text = t(f"control.{action.name}", mode=mode, meaning=t(f"control.{action.name}.{mode}"))
        # Plan and Ask hold back whatever the permission mode would allow.
        blocking = str(result.get("interaction_mode") or "agent")
        if action.name == "permission" and blocking != "agent":
            text += " " + t("control.permission.limited", mode=blocking)
        return text if action.argument else f"{text}\n{t(f'control.{action.name}.usage')}"
    if action.name == "cancel_queued":
        return _queue_text(action.argument, result)
    if action.name == "effort":
        return effort_notice(result)
    if action.name == "mcp":
        return mcp_text(result["mcp_servers"])
    if action.name == "environment":
        return t(
            "control.environment", environment=result.get("environment"),
            execution_root=result.get("execution_root"), project_root=result.get("project_root"),
        )
    if action.name == "reference":
        paths = [result] if action.argument else result.get("references") or []
        listing = "  ".join(f"@{item.get('path')}" for item in paths)
        return t("control.reference", listing=listing) if listing else t("control.reference.none")
    return ""


_MCP_ADVICE = frozenset({
    "config", "command_not_found", "exited", "timeout", "unreachable", "auth_required", "protocol", "lost",
})


def mcp_text(servers: list[dict[str, Any]]) -> str:
    """Every configured server: its state, why it is not usable, and what to do about it."""
    if not servers:
        return t("control.mcp.none")
    lines = [t("control.mcp")]
    for server in servers:
        state = t(f"control.mcp.{server['status']}", count=server["tool_count"])
        lines.append(f"  {server['name']}  {state}")
        if server.get("error") and server["status"] != "connected":
            lines.extend(f"    {line}" for line in str(server["error"]).splitlines())
        if server.get("reason") in _MCP_ADVICE and server["status"] in {"failed", "auth_required"}:
            lines.append("    " + t(f"control.mcp.advice.{server['reason']}", name=server["name"]))
        lines.extend(f"    {note}" for note in server.get("notes") or ())
    lines.append(t("control.mcp.usage"))
    return "\n".join(lines)


def _queue_text(wanted: str, result: dict[str, Any]) -> str:
    if result.get("cancelled"):
        return t("control.queue.cancelled", message=_queued_line(result["cancelled"]))
    lines = [t("control.queue.gone", number=_start(wanted, 20))] if wanted else []
    if result["queued"]:
        lines.append(t("control.queue"))
        lines.extend(f"  {_queued_line(item)}" for item in result["queued"])
        lines.append(t("control.queue.usage"))
    else:
        lines.append(t("control.queue.none"))
    return "\n".join(lines)


def _queued_line(item: dict[str, Any]) -> str:
    files = ", ".join(str(record.get("filename") or "") for record in item.get("attachments") or ())
    return f"{item['number']}  {_start(str(item.get('prompt') or '') or files, 60)}"


def _start(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _status_text(summary: dict[str, Any], subagents: list[Any]) -> str:
    execution = str(summary.get("execution") or "")
    rows = [
        ("control.status.state", " ".join(part for part in (execution, str(summary.get("queue_reason") or "")) if part)),
        ("control.status.session", summary.get("session_id")),
        ("control.status.directory", f"{summary.get('execution_root')} ({summary.get('environment')})"),
        ("control.status.model", summary.get("model")),
        ("control.status.permission", summary.get("permission_mode")),
        ("control.status.mode", summary.get("interaction_mode")),
        ("control.status.subagents", len(subagents) or None),
    ]
    return "\n".join(f"{t(name)}: {value}" for name, value in rows if value)


__all__ = ["control_text", "help_text", "mcp_text", "session_commands"]
