"""What Codex keeps in ``~/.codex``, and skills it shares in ``~/.agents``."""

from __future__ import annotations

import ast
import json
import re
import shlex
from collections.abc import Iterator, Mapping
from itertools import islice, product
from pathlib import Path
from typing import Any

from ...core.compat import tomllib
from ...domain.model.migration import (
    ForeignAgentFile,
    ForeignCall,
    ForeignRule,
    ForeignSession,
    ForeignSetup,
    ForeignSkill,
    LeftOut,
    Said,
)
from .files import (
    ends_of,
    foreign_skills,
    instructions_text,
    markdown,
    read_json,
    recent_files,
    seconds,
    usable_hooks,
)

# What Codex adds to the messages of the person: its surroundings, instructions and skills.
_ADDED = re.compile(r"\s*(?:<[a-z_]+>|# AGENTS\.md instructions)")
_SHELL = {"shell", "exec_command", "shell_command", "local_shell"}
_OTHER_SETTINGS = {
    "model": "own_choice", "model_provider": "own_choice", "sandbox_mode": "own_choice", "approval_policy": "own_choice",
    "notify": "no_such_thing", "plugins": "plugins",
}
_EFFECTS = {"prompt": "ask", "forbidden": "deny"}


class Codex:
    key, name = "codex", "Codex"

    def __init__(self, home: Path | None = None) -> None:
        self._home = home or Path.home()
        self.root = self._home / ".codex"

    def exists(self) -> bool:
        return self.root.is_dir()

    def read(self, project: Path | None) -> ForeignSetup:
        left: list[LeftOut] = []
        config = self._config(left)
        for key, reason in _OTHER_SETTINGS.items():
            if value := config.get(key):
                left.append(LeftOut(key, reason, value if isinstance(value, str) else ""))
        skills, _ = foreign_skills(self.root, left)
        shared, _ = foreign_skills(self._home / ".agents", left)
        known = {item.name for item in skills}
        skills += [item for item in shared if item.name not in known]
        skills += self._prompts({item.name for item in skills})
        hooks = config.get("hooks") if isinstance(config.get("hooks"), dict) else read_json(self.root / "hooks.json", left).get("hooks")
        return ForeignSetup(
            self.root, instructions_text(self.root / "AGENTS.md"), tuple(dict.fromkeys(self._rules(left))),
            dict(_servers(config.get("mcp_servers"), left)), usable_hooks(hooks, left), tuple(skills), tuple(self._agents(left)),
            tuple(self._sessions()), tuple(left),
        )

    def _config(self, left: list[LeftOut]) -> dict[str, Any]:
        try:
            return tomllib.loads((self.root / "config.toml").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            left.append(LeftOut("config.toml", "unreadable", str(exc)))
            return {}

    def _prompts(self, known: set[str]) -> Iterator[ForeignSkill]:
        for path in sorted((self.root / "prompts").glob("*.md")) if (self.root / "prompts").is_dir() else ():
            name = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")
            body = instructions_text(path)
            if name and body and name not in known:
                body = re.sub(r"\A---\n.*?\n---\n", "", body, flags=re.DOTALL).strip()
                about = next((line.strip("# ").strip() for line in body.splitlines() if line.strip("# ")), name)[:200]
                yield ForeignSkill(name, about, text=markdown({"name": name, "description": about}, body))

    def _agents(self, left: list[LeftOut]) -> Iterator[ForeignAgentFile]:
        for path in sorted((self.root / "agents").glob("*.toml")) if (self.root / "agents").is_dir() else ():
            try:
                given = tomllib.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                left.append(LeftOut(f"subagent {path.stem}", "unreadable", str(exc)))
                continue
            name = re.sub(r"[^a-z0-9]+", "-", str(given.get("name") or path.stem).lower()).strip("-")
            body = str(given.get("developer_instructions") or "").strip()
            if not name or not body:
                left.append(LeftOut(f"subagent {path.stem}", "unusable", "it has no instructions"))
                continue
            about = " ".join(str(given.get("description") or name).split())
            yield ForeignAgentFile(name, markdown({"name": name, "description": about}, body))

    def _rules(self, left: list[LeftOut]) -> Iterator[ForeignRule]:
        """``prefix_rule(pattern=["git", "push"], decision="allow")`` in ``rules/*.rules``, which is a subset of Python."""
        for path in sorted((self.root / "rules").glob("*.rules")) if (self.root / "rules").is_dir() else ():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, SyntaxError) as exc:
                left.append(LeftOut(path.name, "unreadable", str(exc)))
                continue
            for node in tree.body:
                yield from _rule(node, left)

    def _sessions(self) -> Iterator[ForeignSession]:
        names = self._thread_names()
        for path, changed in recent_files(self.root / "sessions", "*/*/*/*.jsonl"):
            head, tail = ends_of(path)
            meta = next((row.get("payload") or {} for row in head if row.get("type") == "session_meta"), {})
            # Subagents and runs of scripts are not conversations of the person.
            if not meta.get("cwd") or isinstance(meta.get("source"), dict) or meta.get("source") == "exec":
                continue
            first = next((text for row in head if (text := _typed(row.get("payload") or {}))), "")
            title = names.get(str(meta.get("id") or "")) or first
            # Without a message in the whole file, it was opened and closed again.
            if title and (first or tail):
                yield ForeignSession(path, " ".join(title.split())[:120], Path(str(meta["cwd"])), changed)

    def _thread_names(self) -> dict[str, str]:
        names: dict[str, str] = {}
        try:
            lines = (self.root / "session_index.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return names
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("thread_name"):
                names[str(row.get("id"))] = str(row["thread_name"])
        return names

    def conversation(self, session: ForeignSession) -> list[Said]:
        said: list[Said] = []
        calls: dict[str, ForeignCall] = {}
        with session.path.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("payload"), dict):
                    _take(row, said, calls)
        return said


def _take(row: dict[str, Any], said: list[Said], calls: dict[str, ForeignCall]) -> None:
    payload, at = row["payload"], seconds(row.get("timestamp"))
    kind = payload.get("type")
    if row.get("type") == "compacted" and str(payload.get("message") or "").strip():
        said.append(Said("summary", str(payload["message"]), at=at))
    elif row.get("type") == "event_msg" and kind == "turn_aborted" and said:
        said[-1].stopped = True
    elif row.get("type") == "event_msg" and kind == "thread_rolled_back":
        _roll_back(said, int(payload.get("num_turns") or 0))
    elif row.get("type") != "response_item":
        return
    elif kind == "message" and payload.get("role") == "user":
        if text := _typed(payload):
            said.append(Said("user", text, at=at))
    elif kind == "message" and payload.get("role") == "assistant":
        if text := _text(payload.get("content")):
            said.append(Said("assistant", text, at=at))
    elif kind in {"function_call", "custom_tool_call", "local_shell_call"}:
        call = _call(payload, at)
        calls[call.id] = call
        # Calls follow the words they belong to.
        if not said or said[-1].who != "assistant" or any(item.answered for item in said[-1].calls):
            said.append(Said("assistant", at=at))
        said[-1].calls.append(call)
    elif kind in {"function_call_output", "custom_tool_call_output"} and (found := calls.get(str(payload.get("call_id")))):
        found.answered, found.ended_at = True, at
        output = payload.get("output")
        found.output = output if isinstance(output, str) else _text(output)


def _roll_back(said: list[Said], turns: int) -> None:
    for _ in range(turns):
        while said:
            if said.pop().who == "user":
                break


def _typed(payload: Mapping[str, Any]) -> str:
    if payload.get("type") != "message" or payload.get("role") != "user":
        return ""
    parts = payload.get("content") if isinstance(payload.get("content"), list) else []
    texts = []
    for item in parts:  # type: ignore[union-attr]
        if not isinstance(item, dict):
            continue
        if item.get("type") == "input_image":
            texts.append("[An image that was not imported]")
        elif (text := str(item.get("text") or "").strip()) and not _ADDED.match(text):
            texts.append(text)
    return "\n\n".join(texts)


def _text(content: object) -> str:
    parts = content if isinstance(content, list) else []
    return "\n".join(str(item["text"]) for item in parts if isinstance(item, dict) and item.get("text"))


def _call(payload: Mapping[str, Any], at: float | None) -> ForeignCall:
    name = str(payload.get("name") or "shell")
    given: Any = payload.get("arguments")
    if payload.get("type") == "local_shell_call":
        given = payload.get("action")
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            given = {"input": given}
    arguments = dict(given) if isinstance(given, dict) else {"input": str(payload.get("input") or "")}
    if name in _SHELL and (command := arguments.get("cmd") or arguments.get("command")):
        if isinstance(command, list):
            words = [str(word) for word in command]
            command = words[-1] if words[1:2] == ["-lc"] else " ".join(words)
        name, arguments = "shell", {"command": str(command)}
    return ForeignCall(str(payload.get("call_id") or payload.get("id") or ""), name, arguments, started_at=at)


def _servers(given: object, left: list[LeftOut]) -> Iterator[tuple[str, dict[str, Any]]]:
    for name, item in given.items() if isinstance(given, dict) else ():
        if not isinstance(item, dict):
            continue
        entry: dict[str, Any] = {}
        if item.get("command"):
            entry = {"command": item["command"], "args": list(item.get("args") or [])}
            env = {**dict(item.get("env") or {}), **{key: f"${{{key}}}" for key in item.get("env_vars") or () if isinstance(key, str)}}
            if env:
                entry["env"] = env
        elif item.get("url"):
            headers = dict(item.get("http_headers") or {})
            headers.update({key: f"${{{variable}}}" for key, variable in (item.get("env_http_headers") or {}).items()})
            if item.get("bearer_token_env_var"):
                headers["Authorization"] = f"Bearer ${{{item['bearer_token_env_var']}}}"
            entry = {"type": "http", "url": item["url"], **({"headers": headers} if headers else {})}
        for ours, theirs in (("timeout", "tool_timeout_sec"), ("startup_timeout", "startup_timeout_sec")):
            if isinstance(item.get(theirs), (int, float)):
                entry[ours] = item[theirs]
        if item.get("enabled") is False:
            entry["enabled"] = False
        if item.get("enabled_tools") or item.get("disabled_tools"):
            left.append(LeftOut(f"{name}: enabled_tools, disabled_tools", "server_tools"))
        if item.get("cwd"):
            left.append(LeftOut(f"{name}: cwd", "server_folder"))
        yield str(name), entry


def _rule(node: ast.stmt, left: list[LeftOut]) -> Iterator[ForeignRule]:
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call) or getattr(node.value.func, "id", "") != "prefix_rule":
        return
    try:
        given = {str(word.arg): ast.literal_eval(word.value) for word in node.value.keywords}
    except ValueError:
        return
    pattern, decision = given.get("pattern"), given.get("decision", "allow")
    # A word may be a list of alternatives.
    choices = [word if isinstance(word, list) else [word] for word in pattern] if isinstance(pattern, list) else []
    for words in islice(product(*choices), 50) if choices else ():
        if not all(isinstance(word, str) for word in words):
            left.append(LeftOut(str(pattern), "allow_rule"))
            return
        shown = " ".join(words)
        if decision == "allow":
            yield ForeignRule("allow", shown, command=shlex.join(words))
        elif effect := _EFFECTS.get(str(decision)):
            yield ForeignRule(effect, shown, rule=f"shell({shown} *)")  # type: ignore[arg-type]


__all__ = ["Codex"]
