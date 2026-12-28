"""What Claude Code keeps in ``~/.claude`` and ``~/.claude.json``."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from ...domain.model.migration import (
    ForeignAgentFile,
    ForeignCall,
    ForeignRule,
    ForeignSession,
    ForeignSetup,
    LeftOut,
    Said,
)
from .files import (
    ends_of,
    foreign_skills,
    instructions_text,
    read_json,
    recent_files,
    seconds,
    usable_hooks,
)

_TAGS = re.compile(r"<(?P<tag>system-reminder|local-command-\w+|command-message)>.*?</(?P=tag)>\s*", re.DOTALL)
_COMMAND = re.compile(r"<command-name>(?P<name>.*?)</command-name>(?:.*?<command-args>(?P<args>.*?)</command-args>)?", re.DOTALL)
_SHELL_LINE = re.compile(r"<bash-input>(?P<command>.*?)</bash-input>", re.DOTALL)
_NOT_TYPED = re.compile(r"\s*<(?:task-notification|bash-std\w+|ci-monitor-event|teammate-message)\b")
_STOPPED = "[Request interrupted by user"
# Settings that have no counterpart, or that hold what each tool needs for itself.
_OTHER_SETTINGS = {
    "model": "own_choice", "env": "environment", "enabledPlugins": "plugins", "statusLine": "no_such_thing",
    "outputStyle": "no_such_thing",
}
_TOOLS = {"Bash": "shell", "Read": "read", "Write": "write", "Edit": "edit", "Grep": "grep", "Glob": "glob", "WebFetch": "web_fetch", "WebSearch": "web_search"}


class ClaudeCode:
    key, name = "claude", "Claude Code"

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()
        self.root = self._home / ".claude"

    def exists(self) -> bool:
        return self.root.is_dir()

    def read(self, project: Path | None) -> ForeignSetup:
        left: list[LeftOut] = []
        settings = read_json(self.root / "settings.json", left)
        state = read_json(self._home / ".claude.json", left)
        rules = list(_rules(settings, "user", left))
        servers = dict(state.get("mcpServers") or {})
        if project is not None:
            for name in ("settings.json", "settings.local.json"):
                rules += _rules(read_json(project / ".claude" / name, left), "project", left)
            own = (state.get("projects") or {}).get(str(project)) or {}
            # Kept by Claude Code for this person in this project; the project's .mcp.json is read anyway.
            servers = {**servers, **(own.get("mcpServers") or {})}
        for key, reason in _OTHER_SETTINGS.items():
            if settings.get(key):
                left.append(LeftOut(key, reason))
        skills, agents = foreign_skills(self.root, left)
        return ForeignSetup(
            self.root, instructions_text(self.root / "CLAUDE.md"), tuple(dict.fromkeys(rules)), servers,
            usable_hooks(settings.get("hooks"), left), tuple(skills),
            tuple(ForeignAgentFile(name, text) for name, text in agents), tuple(self._sessions()), tuple(left),
        )

    def _sessions(self) -> Iterator[ForeignSession]:
        for path, changed in recent_files(self.root / "projects", "*/*.jsonl"):
            head, tail = ends_of(path)
            cwd = next((str(row["cwd"]) for row in (*head, *tail) if row.get("cwd")), "")
            # Runs of scripts are not conversations; Claude Code does not list them either.
            if not cwd or any(str(row.get("entrypoint") or "").startswith("sdk") for row in head):
                continue
            titles = [str(row.get("customTitle") or "") for row in (*head, *tail) if row.get("type") == "custom-title"]
            titles += [str(row.get("aiTitle") or "") for row in (*head, *tail) if row.get("type") == "ai-title"][-1:]
            first = next((text for row in head if (text := _typed(row))), "")
            title = next((item for item in reversed(titles) if item.strip()), "") or first
            if title and (first or tail):
                yield ForeignSession(path, " ".join(title.split())[:120], Path(cwd), changed)

    def conversation(self, session: ForeignSession) -> list[Said]:
        with session.path.open(encoding="utf-8", errors="replace") as lines:
            rows = [row for row in map(_row, lines) if row is not None]
        return _said(_shown(rows))


def _row(line: str) -> dict[str, Any] | None:
    # Most lines of a long file are its own bookkeeping.
    if '"uuid"' not in line:
        return None
    try:
        row = json.loads(line)
    except ValueError:
        return None  # the last line of a process that was killed
    return row if isinstance(row, dict) and row.get("uuid") else None


def _content(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [item for item in content if isinstance(item, dict)] if isinstance(content, list) else []


def _shown(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows of the last branch: going back to an earlier message starts another one in the same file."""
    by_id = {row["uuid"]: row for row in rows}
    talk = [row for row in rows if row.get("type") in {"user", "assistant"} and not row.get("isSidechain")]
    if not talk:
        return []
    chain: set[str] = set()
    step: Any = talk[-1]["uuid"]
    while step and step not in chain and step in by_id:
        chain.add(step)
        row = by_id[step]
        step = row.get("parentUuid") or row.get("logicalParentUuid")
    # Calls made side by side are written as rows of their own, and only one of them is on the path.
    replies = {(row.get("message") or {}).get("id") for row in talk if row["uuid"] in chain and row["type"] == "assistant"} - {None}
    kept = [row for row in talk if row["uuid"] in chain or (row.get("message") or {}).get("id") in replies]
    calls = {item.get("id") for row in kept for item in _content(row) if item.get("type") == "tool_use"}
    names = {row["uuid"] for row in kept}
    shown: dict[str, dict[str, Any]] = {}
    for row in talk:
        answers = any(item.get("type") == "tool_result" and item.get("tool_use_id") in calls for item in _content(row))
        if row["uuid"] in names or answers:
            shown.setdefault(row["uuid"], row)
    return list(shown.values())


def _typed(row: Mapping[str, Any]) -> str:
    """What the person wrote in a row, or nothing."""
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary"):
        return ""
    kind = (row.get("origin") or {}).get("kind") if isinstance(row.get("origin"), dict) else None
    if kind not in {None, "human", "unclassified"}:
        return ""
    parts: list[str] = []
    for item in _content(row):
        text = str(item.get("text") or "")
        if item.get("type") == "image":
            parts.append("[An image that was not imported]")
        elif item.get("type") != "text" or _NOT_TYPED.match(text) or text.startswith(_STOPPED):
            continue
        elif command := _COMMAND.search(text):
            parts.append(f"/{command['name'].strip().lstrip('/')} {(command['args'] or '').strip()}".strip())
        elif command := _SHELL_LINE.search(text):
            parts.append(f"! {command['command'].strip()}")
        else:
            parts.append(_TAGS.sub("", text).strip())
    return "\n\n".join(part for part in parts if part)


def _said(rows: Iterable[dict[str, Any]]) -> list[Said]:
    said: list[Said] = []
    calls: dict[str, ForeignCall] = {}
    reply = None
    for row in rows:
        at, content = seconds(row.get("timestamp")), _content(row)
        if row["type"] == "assistant":
            identity = (row.get("message") or {}).get("id") or row["uuid"]
            text = "\n\n".join(str(item.get("text") or "") for item in content if item.get("type") == "text").strip()
            if identity != reply or not said or said[-1].who != "assistant":
                said.append(Said("assistant", at=at))
                reply = identity
            message = said[-1]
            message.text = "\n\n".join(part for part in (message.text, text) if part)
            message.at = at
            for item in content:
                if item.get("type") == "tool_use":
                    call = _call(item, at)
                    calls[call.id] = call
                    message.calls.append(call)
            continue
        if row.get("isCompactSummary"):
            said.append(Said("summary", "\n\n".join(str(item.get("text") or "") for item in content), at=at))
            continue
        for item in content:
            if item.get("type") == "tool_result" and (call := calls.get(str(item.get("tool_use_id")))) is not None:
                call.answered, call.ok, call.ended_at = True, not item.get("is_error"), at
                call.output = _output(item.get("content"))
        if any(str(item.get("text") or "").startswith(_STOPPED) for item in content) and said:
            said[-1].stopped = True
        if text := _typed(row):
            said.append(Said("user", text, at=at))
    return said


def _call(item: Mapping[str, Any], at: float | None) -> ForeignCall:
    given = item.get("input")
    arguments = dict(given) if isinstance(given, dict) else {}
    name = str(item.get("name") or "tool")
    # Under Wright's names a page shows them as its own.
    if name in _TOOLS:
        renamed = {"file_path": "file", "old_string": "old_text", "new_string": "new_text"}
        arguments = {renamed.get(key, key): value for key, value in arguments.items()}
    return ForeignCall(str(item.get("id") or ""), _TOOLS.get(name, name), arguments, started_at=at)


def _output(content: object) -> str:
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n".join(str(item.get("text") or f"[{item.get('type')}]") for item in parts if isinstance(item, dict))


def _rules(settings: Mapping[str, Any], scope: Any, left: list[LeftOut]) -> Iterator[ForeignRule]:
    permissions = settings.get("permissions")
    if not isinstance(permissions, dict):
        return
    for effect in ("deny", "ask"):
        for text in _texts(permissions.get(effect)):
            yield ForeignRule(effect, text, rule=text, scope=scope)  # type: ignore[arg-type]
    for text in _texts(permissions.get("allow")):
        command = re.fullmatch(r"Bash\((.+?)(?::| )\*\)", text)
        host = re.fullmatch(r"WebFetch\(domain:([^*\s]+)\)", text)
        if command and "*" not in command[1]:
            yield ForeignRule("allow", text, command=command[1], scope=scope)
        elif host:
            yield ForeignRule("allow", text, host=host[1], scope=scope)
        else:
            left.append(LeftOut(text, "allow_rule"))
    if permissions.get("defaultMode"):
        left.append(LeftOut("defaultMode", "own_choice", str(permissions["defaultMode"])))
    for folder in _texts(permissions.get("additionalDirectories")):
        left.append(LeftOut(folder, "folder"))


def _texts(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


__all__ = ["ClaudeCode"]
