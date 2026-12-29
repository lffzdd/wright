"""Shared session control commands.

CLI and TUI parse the same verbs and call the same session methods. The
words are control syntax, not model instructions.
"""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...domain.model.blocks import BLOCK_IDS, PRESETS, from_stored
from ...domain.model.session.goal import GoalError, parse_goal_command
from ...domain.model.work import DEFAULT_WORK
from ..session_runtime.errors import SessionServiceError


@dataclass(frozen=True)
class ControlAction:
    name: str
    argument: str = ""


_IMMEDIATE = {
    "/stop": "stop_current",
    "/stop-all": "stop_all",
    "/cancel": "cancel_queued",
    "/tasks": "tasks",
    "/status": "status",
    "/context": "context",
    "/diff": "diff",
    "/copy": "copy",
    "/export": "export",
    "/model": "model",
    "/effort": "effort",
    "/mode": "mode",
    "/permission": "permission",
    "/start": "start_plan",
    "/allow": "allow",
    "/ref": "reference",
    "/doc": "document",
    "/rewind": "rewind",
    "/mcp": "mcp",
    "/blocks": "blocks",
    "/work": "work",
    "/hooks": "hooks",
    "/env": "environment",
    "/environment": "environment",
    "/close": "close",
    "/new": "new",
    "/clear": "new",
    "/rename": "rename",
    "/resume": "resume",
    "/background": "background",
    "/bg": "background",
    "/exit": "exit",
    "/quit": "exit",
}


def interpret_control(text: str) -> ControlAction | None:
    """Recognize a control line. Ordinary text, including ``@`` mentions, is not one."""

    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    head, _, tail = stripped.partition(" ")
    if head.lower() == "/goal":
        return _goal_control(stripped)
    name = _IMMEDIATE.get(head.lower())
    if name is None:
        return None
    return ControlAction(name, tail.strip())


def _goal_control(text: str) -> ControlAction | None:
    """Showing or changing the goal happens at once, also during a turn. Setting one is a message."""
    try:
        action, _given = parse_goal_command(text)
    except GoalError:
        return None  # refused where the message is taken up
    return None if action == "set" else ControlAction("goal", action)


def next_mode(interaction: str, permission: str, *, working: bool = False) -> dict[str, str] | None:
    """What Shift+Tab changes: ask first, edit freely, plan, and round again.

    ``auto`` and ``bypass`` are not on the way, and stay what they are after a
    look at Plan. None when the change has to wait until the turn is over.
    """
    planning = interaction != "agent" or permission == "plan"
    if working:
        return None if planning or permission not in _STEPS else {"permission_mode": _STEPS[permission]}
    if planning:
        return {"interaction_mode": "agent", "permission_mode": "default" if permission in {"acceptEdits", "plan"} else permission}
    return {"permission_mode": "acceptEdits"} if permission == "default" else {"interaction_mode": "plan"}


_STEPS = {"default": "acceptEdits", "acceptEdits": "default"}


def cycle_mode(service: Any) -> tuple[ControlAction, dict[str, Any]]:
    """Take the next step of Shift+Tab, and return it as the command that does the same."""
    summary = service.summary()
    change = next_mode(
        str(summary.get("interaction_mode") or "agent"), str(summary.get("permission_mode") or "default"),
        working=summary.get("execution") != "idle",
    )
    if change is None:
        raise coded(SessionServiceError("this mode can only change when the session is idle"), "error.mode_busy")
    result = service.set_execution_policy(**change)
    name = "mode" if result["interaction_mode"] != "agent" else "permission"
    return ControlAction(name, result[f"{'interaction' if name == 'mode' else 'permission'}_mode"]), result


def unknown_command(text: str, known: Iterable[str]) -> str:
    """The mistyped command at the start of ``text``, or nothing when it is a message.

    A message may start with a path, so only a single word that names no file counts.
    """
    head = text.split(maxsplit=1)[0] if text.strip() else ""
    if not re.fullmatch(r"/[A-Za-z][\w:.-]*", head) or head.lower() in {*_IMMEDIATE, *known} or os.path.exists(head):
        return ""
    return head


def apply_control(
    service: Any, action: ControlAction, *, plan_prompt: str = "Carry out the plan.",
) -> dict[str, Any]:
    """Perform a control against an open session.

    Navigation (``new``, ``resume``, ``close``, ``exit``) is returned to the
    adapter, which also takes text out of the terminal (``copy``, ``export``). Stopping, answering policy, and staging references stay here.
    ``plan_prompt`` is the message that ``/start`` sends.
    """

    if action.name in {"new", "resume", "close", "exit"}:
        return {"navigation": action.name, "argument": action.argument}
    if action.name == "stop_current":
        return service.stop_current()
    if action.name == "stop_all":
        return service.stop_all()
    if action.name == "cancel_queued":
        return _cancel_queued(service, action.argument)
    if action.name == "tasks":
        return _tasks(service, action.argument)
    if action.name == "status":
        return service.activity()
    if action.name == "context":
        return service.context_usage()
    if action.name == "diff":
        return service.session_changes(action.argument)
    if action.name == "model":
        if not action.argument:
            return {"model": service.summary().get("model")}
        return service.set_model(action.argument)
    if action.name == "effort":
        summary = service.set_effort(action.argument) if action.argument else service.summary()
        return {"reasoning_effort": summary["reasoning_effort"], "takes_effort": summary["takes_effort"]}
    if action.name in {"mode", "permission"} and not action.argument:
        summary = service.summary()
        return {key: summary.get(key) for key in ("interaction_mode", "permission_mode")}
    if action.name == "mode":
        if action.argument not in {"agent", "plan", "ask"}:
            raise ValueError("mode must be agent, plan, or ask")
        return service.set_execution_policy(interaction_mode=action.argument)
    if action.name == "permission":
        if action.argument not in {"default", "acceptEdits", "auto", "bypass", "plan"}:
            raise ValueError("permission must be default, acceptEdits, auto, bypass, or plan")
        return service.set_execution_policy(permission_mode=action.argument)
    if action.name == "start_plan":
        if action.argument not in {"", "default", "acceptEdits", "auto", "bypass"}:
            raise ValueError("the permission mode must be default, acceptEdits, auto, or bypass")
        return service.start_plan(plan_prompt, permission_mode=action.argument or None)
    if action.name == "allow":
        return _allow(service, action.argument)
    if action.name == "reference":
        if not action.argument:
            return {"references": service.staged_references()}
        return service.stage_reference(action.argument)
    if action.name == "document":
        path_text, data = _read_user_file(action.argument, Path(service.runtime.session_state.workspace_dir))
        return service.add_document(service.session_id, path_text, data)
    if action.name == "rename":
        if not action.argument:
            return {"title": service.summary().get("user_goal")}
        return {"title": service.relabel(action.argument).get("user_goal"), "renamed": True}
    if action.name == "rewind":
        return _rewind(service, action.argument)
    if action.name == "mcp":
        return _mcp(service, action.argument)
    if action.name == "blocks":
        return _blocks(service, action.argument)
    if action.name == "work":
        if action.argument:
            service.set_work(work_named(service.works()["works"], action.argument))
        return {**service.works(), "chosen": bool(action.argument)}
    if action.name == "hooks":
        if action.argument not in {"", "trust", "distrust"}:
            raise ValueError("use /hooks, /hooks trust or /hooks distrust")
        return service.trust_project_hooks(action.argument == "trust") if action.argument else service.project_hooks()
    if action.name == "goal":
        before = service.summary().get("goal")
        after = before if action.argument == "show" else service.change_goal(action.argument)["goal"]
        return {"goal": after, "changed": after != before}
    if action.name == "environment":
        summary = service.summary()
        return {
            "environment": summary.get("environment"),
            "execution_root": summary.get("execution_root"),
            "project_root": summary.get("project_root"),
            "fixed": True,
        }
    raise ValueError(f"unsupported control {action.name}")


def _allow(service: Any, argument: str) -> dict[str, Any]:
    """List what is open outside the project, or open one file or folder for this session, or close it again."""
    if not argument:
        return {"opened": service.opened_paths()}
    verb, _, path = argument.partition(" ")
    if verb not in {"write", "remove"}:
        verb, path = "read", argument
    path = path.strip()
    if not path:
        raise ValueError("use /allow, /allow PATH, /allow write PATH or /allow remove PATH")
    path = os.path.expanduser(path)
    if verb == "remove":
        return {"closed": service.close_path(path)}
    return {"allowed": service.open_path(path, write=verb == "write")}


def _mcp(service: Any, argument: str) -> dict[str, Any]:
    """List the MCP servers, or turn one on or off, or connect it again."""
    if not argument:
        return {"mcp_servers": service.mcp_servers()}
    verb, _, name = argument.partition(" ")
    name = name.strip()
    if verb not in {"on", "off", "reconnect", "trust", "distrust"} or not name:
        raise ValueError(
            "use /mcp, /mcp on NAME, /mcp off NAME, /mcp reconnect NAME, /mcp trust NAME or /mcp distrust NAME"
        )
    if verb in {"trust", "distrust"}:
        rows = service.mcp_servers()
        waiting = [row["name"] for row in rows if row["status"] == "untrusted"]
        for one in waiting if name == "all" else [name]:
            rows = service.trust_mcp_server(one, verb == "trust")
    elif verb == "reconnect":
        rows = service.reconnect_mcp_server(name)
    else:
        rows = service.set_mcp_server(name, verb == "on")
    return {"mcp_servers": rows}


def work_named(works: Iterable[Mapping[str, Any]], text: str) -> str:
    """The id of the work that someone names by its name or its id; empty for Wright as the settings make it."""
    wanted = text.strip().casefold()
    if wanted in {DEFAULT_WORK, "default"}:
        return ""
    rows = list(works)
    # An id is what no other work has; two may have one name.
    for key in ("id", "name"):
        for row in rows:
            if str(row[key]).casefold() == wanted:
                return str(row["id"])
    raise coded(ValueError(f"unknown work: {text.strip()}"), "error.work_unknown", name=text.strip())


def _blocks(service: Any, argument: str) -> dict[str, Any]:
    """Show the blocks, use a set of them, or add and take away single ones."""
    if not argument:
        return service.blocks()
    words = argument.split()
    if words == ["default"]:
        return service.set_blocks(None)
    if all(word[0] in "+-" for word in words):
        chosen = list(service.blocks()["on"])
        for word in words:
            name = word[1:]
            if name not in BLOCK_IDS:
                raise coded(ValueError(f"unknown block: {name}"), "error.block_unknown", name=name)
            chosen = [*(item for item in chosen if item != name), *([name] if word[0] == "+" else [])]
        return service.set_blocks(chosen)
    if all(word in BLOCK_IDS or word in PRESETS for word in words):
        words = list(from_stored(words))
    return service.set_blocks(words)


def _rewind(service: Any, argument: str) -> dict[str, Any]:
    """List the messages to go back to, or go back to before the one with that number.

    When files can be restored too, ``files`` or ``chat`` after the number says
    whether they are. Without either, the result only says what would happen.
    """
    points = service.rewind_points()
    if not argument:
        return {"points": points}
    number, _, what = argument.partition(" ")
    what = what.strip()
    if what not in {"", "files", "chat"}:
        raise ValueError("use /rewind, /rewind NUMBER, /rewind NUMBER files or /rewind NUMBER chat")
    point = next((item for item in points if str(item["number"]) == number.removeprefix("#")), None)
    if point is None:
        return {"unknown": number, "points": points}
    plan = service.rewind_files(point["message_id"])
    if not what and restorable_files(plan):
        return {"point": point, "plan": plan}
    return rewind_to(service, point, plan, files=what == "files")


def restorable_files(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in plan["files"] if item["action"] in {"restore", "delete"}]


def rewind_to(service: Any, point: dict[str, Any], plan: dict[str, Any], *, files: bool) -> dict[str, Any]:
    """Take ``point`` and what followed back; with ``files``, also what ``plan`` can restore."""
    taken = service.take_back(point["message_id"], **({"files_revision": plan["revision"]} if files else {}))
    return {"point": point, "plan": plan, "taken": taken}


def _cancel_queued(service: Any, wanted: str) -> dict[str, Any]:
    """List the queued messages, or remove the one with the number (or command id) ``wanted``."""
    if not wanted:
        return {"queued": service.queued_messages()}
    target = next((
        item for item in service.queued_messages()
        if wanted.removeprefix("#") == str(item["number"]) or wanted == item["command_id"]
    ), None)
    if target is not None:
        # It may start between the two calls; the service decides.
        event = service.cancel_queued(uuid4().hex, target["command_id"])
        if event["type"] == "command.accepted":
            return {"cancelled": target}
    return {"cancelled": None, "queued": service.queued_messages()}


def _tasks(service: Any, argument: str) -> dict[str, Any]:
    """List what runs in the background, stop the one with a number, or all, or tell a subagent more."""
    tasks = service.background_tasks()
    if not argument:
        return {"tasks": tasks}
    verb, _, wanted = argument.partition(" ")
    wanted = wanted.strip().removeprefix("#")
    if verb == "tell":
        number, _, text = wanted.partition(" ")
        agent = next((task for task in tasks if str(task["number"]) == number and task["kind"] == "agent"), None)
        if agent is not None and text.strip():
            service.message_subagent(agent["id"], text)
            return {"tasks": tasks, "told": agent}
    if verb != "stop" or not wanted:
        raise ValueError("use /tasks, /tasks stop NUMBER, /tasks stop all or, for a subagent, /tasks tell NUMBER MESSAGE")
    chosen = [task for task in tasks if wanted in {"all", str(task["number"])}]
    stopped = [task for task in chosen if service.stop_background(task["id"])["stopped"]]
    return {"tasks": service.background_tasks(), "wanted": wanted, "stopped": stopped, "stopping": len(chosen) > len(stopped)}


def _read_user_file(argument: str, project: Path) -> tuple[str, bytes]:
    """A relative path starts in the project, wherever Wright itself was started."""
    if not argument:
        raise coded(ValueError("document requires a file path"), "notice.doc_usage")
    path = project / Path(argument).expanduser()
    if not path.exists():
        path = project / Path(_unquoted(argument)).expanduser()
    if not path.exists():
        raise coded(ValueError("document path does not exist"), "error.path_missing", path=path)
    if not path.is_file():
        code = "error.path_is_folder" if path.is_dir() else "error.path_is_special"
        raise coded(ValueError("document path is not a file"), code, path=path)
    return path.name, path.read_bytes()


def _unquoted(typed: str) -> str:
    """A path the way a terminal pastes a dropped file: in quotes, or with ``\\`` before each space."""
    try:
        words = shlex.split(typed, posix=os.name != "nt")
    except ValueError:
        return typed
    return words[0].strip("\"'") if len(words) == 1 else typed


__all__ = ["ControlAction", "apply_control", "interpret_control", "restorable_files", "rewind_to", "unknown_command", "work_named"]
