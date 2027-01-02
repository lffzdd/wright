"""Slash commands and session controls as the terminal interfaces describe them."""

from __future__ import annotations

import time
from collections.abc import Iterable
from typing import Any

from rich.cells import cell_len, set_cell_size
from rich.text import Text

from ..application.session.controls import ControlAction, restorable_files
from ..application.session.dispatch import SlashCommand
from ..application.workspace.references import shown_words
from .command_names import COMMAND_GROUPS, mcp_prompt_commands
from .i18n import effort_notice, failure_text, queue_text, t
from .rendering.activity import duration_text
from .rendering.diff import diff_text
from .rendering.goal import goal_text


def other_sessions(service: Any, limit: int = 12) -> list[dict[str, Any]]:
    """The saved sessions that ``/resume`` can go to: not the one on the screen."""
    saved = service.list_saved_sessions(limit=limit + 1)
    return [item for item in saved if item["session_id"] != service.session_id][:limit]


def help_text(commands: Iterable[SlashCommand], *, own_commands: bool = True) -> str:
    """Every command under the heading it belongs to. ``own_commands``: whether ``!command`` works here."""
    known = {command.name: command for command in commands}
    known.pop("/quit", None)  # another name of /exit
    lines = []
    for group, names in COMMAND_GROUPS:
        rows = [(command.usage, command.description) for name in names if (command := known.pop(name, None))]
        if group == "message" and own_commands:
            rows.append((t("tui.command.own_usage"), t("tui.command.own")))
        if rows:
            lines += _help_rows(group, rows)
    lines += _help_rows("other", [(command.usage, command.description) for command in known.values()])
    return "\n".join(lines).strip()


_USAGE_CELLS = 30


def _help_rows(group: str, rows: list[tuple[str, str]]) -> list[str]:
    lines = ["", t(f"tui.help.group.{group}")]
    for usage, description in rows:
        if cell_len(usage) > _USAGE_CELLS:
            lines.append(f"  {usage}")
            usage = ""
        lines.append(f"  {set_cell_size(usage, _USAGE_CELLS)}  {description}")
    return lines


def control_text(action: ControlAction, result: dict[str, Any], summary: dict[str, Any]) -> str | Text:
    """What a control did, or shows. Empty when the interface has its own way to show it."""
    if action.name == "status":
        return _status_text(summary, result.get("subagents") or [])
    if action.name == "context":
        return _context_text(result["context"], result["usage"])
    if action.name == "diff":
        return _diff_text(result)
    if action.name in {"permission", "mode"}:
        mode = str(result.get(f"{'permission' if action.name == 'permission' else 'interaction'}_mode") or "")
        text = t(f"control.{action.name}", mode=mode, name=mode_name(mode), meaning=t(f"control.{action.name}.{mode}"))
        # Plan and Ask hold back whatever the permission mode would allow.
        blocking = str(result.get("interaction_mode") or "agent")
        if action.name == "permission" and blocking != "agent":
            text += " " + t("control.permission.limited", mode=blocking)
        return text if action.argument else f"{text}\n{t(f'control.{action.name}.usage')}"
    if action.name == "cancel_queued":
        return _queue_text(action.argument, result)
    if action.name == "tasks":
        return _tasks_text(result)
    if action.name == "rewind":
        return _rewind_text(result)
    if action.name == "effort":
        return effort_notice(result)
    if action.name == "mcp":
        return mcp_text(result["mcp_servers"])
    if action.name == "blocks":
        return blocks_text(result)
    if action.name == "work":
        return _works_text(result)
    if action.name == "hooks":
        return project_hooks_text(result)
    if action.name == "allow":
        return _allow_text(result)
    if action.name == "rename":
        return t("control.rename.done" if result.get("renamed") else "control.rename", title=result.get("title"))
    if action.name == "goal":
        if action.argument == "show" or not result["changed"]:
            return t(_GOAL_UNCHANGED[action.argument]) if action.argument != "show" else goal_text(result["goal"])
        return ""  # told by the event of the change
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


_BAR_CELLS = 30
_GOAL_UNCHANGED = {"pause": "notice.goal.not_going", "resume": "notice.goal.nothing_to_resume", "clear": "notice.goal.none"}


def _context_text(context: dict[str, Any], usage: dict[str, Any]) -> str:
    used = context.get("calibrated_used", context["used"])
    limit = context.get("limit")
    if limit:
        share = min(1.0, used / limit)
        filled = round(share * _BAR_CELLS)
        lines = [
            t("control.context.used", used=_tokens(used), limit=_tokens(limit), share=f"{share:.0%}"),
            f"  {'█' * filled}{'░' * (_BAR_CELLS - filled)}",
        ]
    else:
        lines = [t("control.context.used_only", used=_tokens(used))]
    if context.get("fold_at"):
        lines.append(t("control.context.fold_at", tokens=_tokens(context["fold_at"])))
    # Room kept free for the reply is not part of what is used.
    reserve = sum(item["tokens"] for item in context["categories"] if item["group"] == "reserve")
    parts = sorted(
        (item for item in context["categories"] if item["tokens"] and item["group"] != "reserve"),
        key=lambda item: -item["tokens"],
    )
    if parts:
        lines.append(t("control.context.parts"))
        lines.extend(f"  {_tokens(item['tokens']):>7}  {t('context_category.' + item['id'])}" for item in parts)
    if reserve:
        lines.append(t("control.context.reserve", tokens=_tokens(reserve)))
    if not usage["total_tokens"]:
        return "\n".join(lines)
    lines.append(t(
        "control.context.usage", read=_tokens(usage["prompt_tokens"]), cached=_tokens(usage["cache_read_tokens"]),
        written=_tokens(usage["completion_tokens"]),
    ))
    cost = usage["cost_usd"]
    if cost is None:
        lines.append(t("control.context.cost_unknown"))
    elif cost:
        lines.append(t("control.context.cost", cost=f"{cost:.4f}"))
    else:
        lines.append(t("control.context.cost_none"))
    return "\n".join(lines)


def _tokens(count: int) -> str:
    if count < 1_000:
        return str(count)
    return f"{count / 1_000:.1f}k" if count < 999_950 else f"{count / 1_000_000:.2f}M"


# A terminal is no place for a whole rewrite; the files are on disk.
_DIFF_LINES = 1_000


def _diff_text(result: dict[str, Any]) -> str | Text:
    rows = result["changes"]
    if not rows:
        return t("control.diff.none")
    if "patches" in result:
        shown = [
            line for item in result["patches"]
            for line in (item["patch"].splitlines() or [f"{item['path']}: {item['reason'] or t('control.diff.same')}"])
        ]
        text = diff_text("\n".join(shown[:_DIFF_LINES]))
        if len(shown) > _DIFF_LINES:
            text.append(t("control.diff.cut", count=len(shown) - _DIFF_LINES))
        return text
    lines = [t("control.diff.unknown", wanted=_start(result["unknown"], 60))] if result.get("unknown") else []
    lines.append(t("control.diff", count=len(rows)))
    for row in rows:
        note = f"  {t('control.diff.committed')}" if row["committed"] else ""
        lines.append(f"  {row['number']}  {row['path']}  +{row['additions']} -{row['deletions']}{note}")
    lines.append(t("control.diff.usage"))
    return "\n".join(lines)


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
        if server["status"] == "untrusted":
            lines += [f"    {server['summary']}", "    " + t(f"control.mcp.advice.{server['reason']}", name=server["name"])]
        if server.get("reason") in _MCP_ADVICE and server["status"] in {"failed", "auth_required"}:
            lines.append("    " + t(f"control.mcp.advice.{server['reason']}", name=server["name"]))
        lines.extend(f"    {note}" for note in server.get("notes") or ())
        lines.extend(f"    {command.usage}  {command.description}" for command in mcp_prompt_commands([server]))
    lines.append(t("control.mcp.usage"))
    return "\n".join(lines)


def blocks_text(view: dict[str, Any]) -> str:
    """The blocks of this conversation and what each adds to every request."""
    on = set(view["on"])
    total = fixed_tokens(view)
    preset = t(f"control.blocks.{view['preset'] or 'own'}")
    lines = [t("control.blocks", preset=preset, total=f"{total:,}")]
    lines.append(f"  ■ {t('block.basic')}  {view['basic']['tokens']:,}")
    for row in view["blocks"]:
        cost = t("control.blocks.needs") if row["needs"] else f"{row['tokens']:,}"
        lines.append(f"  {'■' if row['id'] in on else '□'} {row['id']}  {t('block.' + row['id'])}  {cost}")
    lines.append(t("control.blocks.usage"))
    return "\n".join(lines)


def _works_text(result: dict[str, Any]) -> str:
    name = result["name"] or "Wright"
    if result["chosen"]:
        return t("control.work.chosen", name=name)
    rows = [{"id": "", "name": "Wright", "description": t("control.work.default")}, *result["works"]]
    lines = [t("control.work", name=name)]
    lines += [f"  {'●' if row['id'] == result['current'] else '○'} {row['name']}  {row['description']}".rstrip() for row in rows]
    return "\n".join([*lines, t("control.work.usage")])


def fixed_tokens(view: dict[str, Any]) -> int:
    """What the blocks that are on, and the basics, add to every request."""
    on = set(view["on"])
    found = view["lookup"]
    lookup = found["tokens"] if on & set(found["blocks"]) else sum(found["in_full"].get(name, 0) for name in on)
    offer = view["offer"]["tokens"] if set(view["offer"]["blocks"]) - on else 0
    # Reading searches by itself where there are no commands for it.
    search = sum(tool["tokens"] for tool in view["search"] if not tool.get("off")) if "read" in on and "shell" not in on else 0
    return view["basic"]["tokens"] + lookup + offer + search + sum(row["tokens"] for row in view["blocks"] if row["id"] in on)


def project_hooks_text(view: dict[str, Any], *, commands: str = "/hooks") -> str:
    """The hooks this repository brings along, whether they run, and how to change that."""
    problems = [
        "  " + t("control.hooks.problem", file=item["file"], reason=_problem_text(item)) for item in view["problems"]
    ]
    if view["status"] == "none":
        return "\n".join([t("control.hooks.none"), *problems])
    return "\n".join([
        t("control.hooks", files=", ".join(view["files"])), *_hook_lines(view), *problems,
        t(f"control.hooks.{view['status']}", commands=commands),
    ])


def _hook_lines(view: dict[str, Any]) -> list[str]:
    return [
        f"  {hook['event']}{'' if hook['matcher'] in {'', '*'} else ' (' + hook['matcher'] + ')'}: {hook['command']}"
        for hook in view["hooks"]
    ]


def _problem_text(item: dict[str, Any]) -> str:
    return failure_text(item.get("code", ""), item.get("params") or {}, fallback=item["text"])


def waiting_text(service: Any) -> str:
    """What the repository brings along and nobody answered for yet, for the start of a session; empty without any."""
    return "\n\n".join(filter(None, (mcp_waiting_text(service), _hooks_waiting_text(service), _setup_waiting_text(service))))


def _hooks_waiting_text(service: Any) -> str:
    read = getattr(service, "project_hooks", None)
    view = read() if callable(read) else {"status": "none"}
    return t("control.hooks.waiting", hooks="\n".join(_hook_lines(view))) if view["status"] == "unasked" else ""


def _setup_waiting_text(service: Any) -> str:
    waiting = getattr(service, "unapproved_setup", None)
    return t("control.worktrees.waiting", commands=_indented(waiting)) if isinstance(waiting, list) and waiting else ""


def worktree_setup_text(view: dict[str, Any]) -> str:
    """The files a new worktree gets and the commands that run in it, with the answer to them."""
    lines = []
    if view["files"]:
        more = view["files_total"] - len(view["files"])
        lines += [t("control.worktrees.files"), _indented([*view["files"], *([t("control.worktrees.more", count=more)] if more else [])])]
    if view["commands"]:
        lines += [t("control.worktrees.commands", file=view["file"]), _indented(view["commands"]), t(f"control.worktrees.{view['status']}")]
    if view["problem"]:
        lines.append(t("control.hooks.problem", file=view["file"], reason=view["problem"]))
    return "\n".join(lines) or t("control.worktrees.none")


def _indented(lines: list[str]) -> str:
    return "\n".join(f"  {line}" for line in lines)


def mcp_waiting_text(service: Any) -> str:
    """What to say when a session opens and its repository has servers nobody answered for; empty without one."""
    waiting = [server for server in getattr(service, "mcp_servers", list)() if server.get("reason") == "unasked"]
    if not waiting:
        return ""
    listed = "\n".join(f"  {server['name']}: {server['summary']}" for server in waiting)
    return t("control.mcp.waiting", servers=listed, name=waiting[0]["name"] if len(waiting) == 1 else "all")


def _allow_text(result: dict[str, Any]) -> str:
    if result.get("closed"):
        return t("control.allow.closed", path=result["closed"]["path"])
    if result.get("allowed"):
        allowed = result["allowed"]
        return t("control.allow.write" if allowed["write"] else "control.allow.read", path=allowed["path"])
    lines = [t("control.allow") if result["opened"] else t("control.allow.none")]
    for item in result["opened"]:
        access = t("control.allow.access.write" if item["write"] else "control.allow.access.read")
        lines.append(f"  {item['path']}  {access}, {t('permission.lifetime.' + item['lifetime'])}")
    lines.append(t("control.allow.usage"))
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


def _tasks_text(result: dict[str, Any]) -> str:
    if "told" in result:
        return t("control.tasks.told", task=_start(result["told"]["name"], 60))
    lines = [t("control.tasks.stopped", task=_start(task["name"], 60)) for task in result.get("stopped") or ()]
    if result.get("stopping"):
        lines.append(t("control.tasks.stopping"))
    elif "wanted" in result and not lines and result["wanted"] != "all":
        lines.append(t("control.tasks.gone", number=_start(result["wanted"], 20)))
    tasks = result["tasks"]
    if not tasks:
        return "\n".join(lines or [t("control.tasks.none")])
    lines.append(t("control.tasks"))
    for task in tasks:
        began = task.get("started_at")
        facts = [
            t(f"control.tasks.{task['kind']}"),
            duration_text(time.time() - began) if began else "",
            *(f"http://localhost:{port}" for port in task["ports"]),
        ]
        lines.append(f"  {task['number']}  {_start(task['name'], 60)}  ({' · '.join(fact for fact in facts if fact)})")
    lines.append(t("control.tasks.usage"))
    if any(task["kind"] == "agent" for task in tasks):
        lines.append(t("control.tasks.usage_agent"))
    return "\n".join(lines)


def _queued_line(item: dict[str, Any]) -> str:
    files = ", ".join(str(record.get("filename") or "") for record in item.get("attachments") or ())
    return f"{item['number']}  {_start(shown_words(str(item.get('prompt') or ''), item.get('quotes') or ()) or files, 60)}"


# A long session lists only its newest messages; the numbers of the others still work.
_POINTS_SHOWN = 20


def _rewind_text(result: dict[str, Any]) -> str:
    if result.get("taken"):
        return _rewound_text(result)
    if result.get("plan"):
        number = result["point"]["number"]
        return "\n".join([rewind_point_line(result["point"]), rewind_plan_text(result["plan"]),
                          t("control.rewind.choose", number=number)])
    if result.get("unknown"):
        return t("control.rewind.unknown", number=_start(result["unknown"], 20))
    points = result["points"]
    if not points:
        return t("control.rewind.none")
    earlier = len(points) - _POINTS_SHOWN
    return "\n".join([
        t("control.rewind"),
        *([f"  {t('control.rewind.more', count=earlier)}"] if earlier > 0 else ()),
        *(f"  {rewind_point_line(item)}" for item in points[-_POINTS_SHOWN:]),
        t("control.rewind.usage"),
    ])


def rewind_point_line(point: dict[str, Any]) -> str:
    text = _start(point["prompt"], 60) or t("control.rewind.images_only", count=point["images"])
    return f"{point['number']}  {text}"


def rewind_plan_text(plan: dict[str, Any]) -> str:
    """Which files would go back, and which would not and why."""
    files = restorable_files(plan)
    back = [
        (t("control.rewind.deleted", path=item["path"]) if item["action"] == "delete" else item["path"])
        + (t("control.rewind.during", command=item["during"]) if item.get("during") else "")
        for item in files
    ]
    lines = [t("control.rewind.restorable"), *(f"  {line}" for line in back)] if back else []
    lines.extend(_left_lines(plan))
    if any(item.get("during") for item in files):
        lines.append(t("control.rewind.yours"))
    if back:
        lines.append(t("control.rewind.shell"))
    return "\n".join(lines)


def _left_lines(plan: dict[str, Any]) -> list[str]:
    left = [f"  {item['path']} ({item['reason']})" for item in plan["files"] if item["action"] == "blocked"]
    return [t("control.rewind.left"), *left] if left else []


def _rewound_text(result: dict[str, Any]) -> str:
    taken = result["taken"]
    lines = [t("control.rewind.done" if taken["prompt"] else "control.rewind.done_empty", number=result["point"]["number"])]
    if taken["restored"]:
        lines.append(t("control.rewind.restored", listing=", ".join(taken["restored"])))
    elif restorable_files(result["plan"]):
        lines.append(t("control.rewind.kept"))
    lines.extend(_left_lines(result["plan"]))
    if taken["images"]:
        lines.append(t("control.rewind.images", listing=", ".join(taken["images"])))
    if taken["files"]:
        lines.append(t("control.rewind.files", listing=", ".join(taken["files"])))
    return "\n".join(lines)


def _start(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _execution_name(execution: str) -> str:
    key = "tui.status." + {"waiting_for_input": "waiting_input"}.get(execution, execution)
    name = t(key)
    return execution if name == key else name


def _status_text(summary: dict[str, Any], subagents: list[Any]) -> str:
    execution = str(summary.get("execution") or "")
    rows = [
        ("control.status.state", " ".join(part for part in (_execution_name(execution), queue_text(summary)) if part)),
        ("control.status.session", summary.get("session_id")),
        ("control.status.directory", f"{summary.get('execution_root')} ({t('control.status.' + str(summary.get('environment') or 'local'))})"),
        ("control.status.model", summary.get("model")),
        ("control.status.permission", mode_name(str(summary.get("permission_mode") or ""))),
        ("control.status.mode", mode_name(str(summary.get("interaction_mode") or ""))),
        ("control.status.subagents", len(subagents) or None),
    ]
    shown = [(t(name), str(value)) for name, value in rows if value]
    width = max(cell_len(name) for name, _ in shown) + 2
    return "\n".join(f"{set_cell_size(name, width)}{value}" for name, value in shown)


def mode_name(mode: str) -> str:
    """An interaction or permission mode as the other interfaces call it."""
    for key in (f"acp.mode.{mode}", f"acp.permission.{mode}"):
        if (name := t(key)) != key:
            return name
    return mode


__all__ = ["control_text", "help_text", "mcp_text", "mode_name", "project_hooks_text", "rewind_plan_text", "rewind_point_line", "waiting_text", "worktree_setup_text"]
