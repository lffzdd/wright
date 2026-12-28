"""Show what another coding agent keeps, and take over what the person chose.

Nothing of the other tool is changed, and nothing Wright has already is replaced.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.logger import get_logger
from ...domain.gateway.foreign_agent import ForeignAgent
from ...domain.model.mcp import mcp_entry_problem, mcp_entry_summary
from ...domain.model.migration import (
    ForeignRule,
    ForeignSession,
    ForeignSetup,
    ForeignSkill,
    LeftOut,
)
from ...domain.model.session import Session
from ...domain.policy.permission.rule_names import wrights_rule
from ..permission.defaults import PermissionDefaults, PermissionDefaultsError
from ..workspace.mcp_config import McpConfigService
from .conversation import imported_session

logger = get_logger(__name__)

MAX_SESSIONS = 50
_MAX_SKILL_BYTES = 50 * 1024 * 1024


class MigrationError(RuntimeError):
    """Nothing could be looked at or taken over."""


@dataclass(frozen=True)
class Places:
    """Where the person's own things are kept in Wright."""

    home: Path
    instructions: Path
    skills: Path
    agents: Path
    # Which conversations were taken over before.
    ledger: Path


@dataclass
class _Item:
    kind: str
    name: str
    title: str
    detail: str = ""
    present: bool = False
    project: str = ""
    at: float | None = None
    take: Callable[[], object] = field(default=lambda: None, repr=False)

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.name}"

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "title": self.title, "detail": self.detail, "present": self.present,
            "project": self.project, "updated_at": self.at,
        }


class Migration:
    def __init__(
        self, tools: Iterable[ForeignAgent], places: Places, *, project: Path | None, permissions: PermissionDefaults,
        servers: McpConfigService, hooks_config: Callable[[], str], set_hooks_config: Callable[[str], None],
        save_session: Callable[[Session, float], None], session_changed: Callable[[Path, str], float | None],
    ) -> None:
        self._tools = {tool.key: tool for tool in tools}
        self._places = places
        self._project = project
        self._permissions = permissions
        self._servers = servers
        self._hooks_config = hooks_config
        self._set_hooks_config = set_hooks_config
        self._save_session = save_session
        self._session_changed = session_changed

    def tools(self) -> list[dict[str, str]]:
        """Those that were used on this computer."""
        return [{"key": tool.key, "name": tool.name} for tool in self._tools.values() if tool.exists()]

    def preview(self, key: str) -> dict[str, Any]:
        tool = self._tool(key)
        items, left = self._plan(tool)
        return {
            "tool": tool.key, "name": tool.name, "items": [item.public() for item in items],
            "left_out": [{"what": item.what, "reason": item.reason, "detail": item.detail} for item in left],
        }

    def take(self, key: str, chosen: Collection[str] | None = None) -> dict[str, Any]:
        """Take over the chosen items, or everything that is new. One that fails does not keep the others back."""
        items, _ = self._plan(self._tool(key))
        done, failed = [], []
        for item in items:
            if item.present or (chosen is not None and item.id not in chosen):
                continue
            try:
                item.take()
            except (OSError, ValueError, RuntimeError) as exc:
                logger.warning("%s was not imported: %s", item.id, exc)
                failed.append({**item.public(), "error": str(exc)})
            else:
                done.append(item.public())
        return {"imported": done, "failed": failed}

    def _tool(self, key: str) -> ForeignAgent:
        tool = self._tools.get(key)
        if tool is None or not tool.exists():
            name = tool.name if tool is not None else key
            raise coded(MigrationError(f"nothing of {name} was found on this computer"), "error.import_nothing", tool=name)
        return tool

    def _plan(self, tool: ForeignAgent) -> tuple[list[_Item], list[LeftOut]]:
        setup = tool.read(self._project)
        left = list(setup.left_out)
        items = [
            *self._instructions(tool, setup), *self._rules(setup.rules, left), *self._mcp(setup, left),
            *self._hooks(tool, setup, left), *self._skills(setup.skills, left), *self._agents(setup),
            *self._sessions(tool, setup.sessions, left),
        ]
        return list({item.id: item for item in items}.values()), left

    def _instructions(self, tool: ForeignAgent, setup: ForeignSetup) -> Iterable[_Item]:
        if not setup.instructions:
            return
        path = self._places.instructions
        have = path.read_text(encoding="utf-8") if path.is_file() else ""

        def add() -> None:
            _write(path, "\n\n".join(part for part in (have.rstrip(), setup.instructions) if part) + "\n")

        lines = [line.strip("# ").strip() for line in setup.instructions.splitlines() if line.strip("# ").strip()]
        yield _Item("instructions", tool.key, str(path), " · ".join(lines[:3])[:200], setup.instructions in have, take=add)

    def _rules(self, rules: Iterable[ForeignRule], left: list[LeftOut]) -> Iterable[_Item]:
        for rule in rules:
            scope = rule.scope if self._permissions.has_project else "user"
            try:
                if rule.effect == "allow":
                    resource = {"kind": "command", "command": rule.command} if rule.command else {"kind": "network", "host": rule.host}
                    present = self._permissions.has_allow(resource, scope)

                    def take(given: dict[str, Any] = resource, where: str = scope) -> object:
                        return self._permissions.add_allow(given, where)
                else:
                    text = wrights_rule(rule.rule, rule.effect)
                    if not text:
                        left.append(LeftOut(rule.text, "restriction"))
                        continue
                    present = self._permissions.has_restriction(text, rule.effect)

                    def take(given: str = text, effect: str = rule.effect, where: str = scope) -> object:  # type: ignore[misc]
                        return self._permissions.add_rule(given, effect, where)
            except PermissionDefaultsError as exc:
                program = rule.command.partition(" ")[0]
                missing = bool(program) and shutil.which(program) is None
                left.append(LeftOut(rule.text, "program_missing" if missing else "allow_rule", "" if missing else str(exc)))
                continue
            yield _Item("permissions", f"{rule.effect}:{scope}:{rule.text}", rule.text, rule.effect, present, take=take)

    def _mcp(self, setup: ForeignSetup, left: list[LeftOut]) -> Iterable[_Item]:
        known = {row["name"] for row in self._servers.describe()["servers"] if row["scope"] == "user"}
        for name, entry in setup.servers.items():
            if problem := mcp_entry_problem(entry):
                left.append(LeftOut(name, "server", problem))
                continue
            yield _Item(
                "mcp", name, name, mcp_entry_summary(entry), name in known,
                take=lambda name=name, entry=entry: self._servers.add_entry(name, entry),
            )

    def _hooks(self, tool: ForeignAgent, setup: ForeignSetup, left: list[LeftOut]) -> Iterable[_Item]:
        if not setup.hooks:
            return
        path = self._places.home / f"{tool.key}-hooks.json"
        now = self._hooks_config()
        if now and Path(now).expanduser() != path:
            left.append(LeftOut("hooks", "hooks_set", now))
            return

        def take() -> None:
            _write(path, json.dumps({"hooks": setup.hooks}, ensure_ascii=False, indent=2) + "\n")
            self._set_hooks_config(str(path))

        yield _Item("hooks", "hooks", ", ".join(setup.hooks), _commands(setup.hooks), bool(now), take=take)

    def _skills(self, skills: Iterable[ForeignSkill], left: list[LeftOut]) -> Iterable[_Item]:
        for skill in skills:
            target = self._places.skills / skill.name
            if skill.folder is not None and not target.exists() and _size(skill.folder) > _MAX_SKILL_BYTES:
                left.append(LeftOut(skill.name, "too_large"))
                continue
            yield _Item(
                "skills", skill.name, skill.name, skill.description, target.exists(),
                take=lambda skill=skill, target=target: _copy_skill(skill, target),
            )

    def _agents(self, setup: ForeignSetup) -> Iterable[_Item]:
        for agent in setup.agents:
            path = self._places.agents / f"{agent.name}.md"
            yield _Item(
                "agents", agent.name, agent.name, "", path.exists(),
                take=lambda path=path, text=agent.text: _write(path, text),
            )

    def _sessions(self, tool: ForeignAgent, sessions: Iterable[ForeignSession], left: list[LeftOut]) -> Iterable[_Item]:
        ledger = self._ledger()
        shown = 0
        for session in sessions:
            if not session.cwd.is_dir():
                left.append(LeftOut(session.title, "folder_missing", str(session.cwd)))
                continue
            if shown >= MAX_SESSIONS:
                break
            shown += 1
            before = ledger.get(str(session.path)) or {}
            identity, then = str(before.get("session_id") or ""), float(before.get("updated_at") or 0)
            changed = self._session_changed(session.cwd, identity) if identity else None
            # One that went on in its own tool is brought up to date, unless it also went on here.
            present = changed is not None and (then >= session.updated_at or abs(changed - then) > 1)
            yield _Item(
                "sessions", hashlib.sha256(str(session.path).encode()).hexdigest()[:16], session.title, "", present,
                str(session.cwd), session.updated_at, take=lambda session=session, again=identity if changed else "": self._take_session(tool, session, again),
            )

    def _take_session(self, tool: ForeignAgent, session: ForeignSession, again: str) -> None:
        made = imported_session(tool.conversation(session), cwd=session.cwd, title=session.title, tool=tool.name, session_id=again)
        self._save_session(made, session.updated_at)
        ledger = self._ledger()
        ledger[str(session.path)] = {"session_id": made.session_id, "updated_at": session.updated_at}
        _write(self._places.ledger, json.dumps(ledger, ensure_ascii=False, indent=2) + "\n")

    def _ledger(self) -> dict[str, dict[str, Any]]:
        try:
            ledger = json.loads(self._places.ledger.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return ledger if isinstance(ledger, dict) else {}


def _commands(hooks: Any) -> str:
    """The programs that hooks run, for the person to see before they agree."""
    found = [
        str(hook.get("command") or hook.get("url") or hook.get("type") or "")
        for groups in hooks.values() for group in groups if isinstance(group, dict)
        for hook in group.get("hooks") or () if isinstance(hook, dict)
    ]
    return " · ".join(dict.fromkeys(item for item in found if item))


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.new")
    fresh.write_text(text, encoding="utf-8")
    fresh.replace(path)


def _size(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def _copy_skill(skill: ForeignSkill, target: Path) -> None:
    if skill.folder is None:
        _write(target / "SKILL.md", skill.text)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=target.parent) as temporary:
        made = Path(temporary) / "skill"
        shutil.copytree(skill.folder, made, ignore=shutil.ignore_patterns(".git"), ignore_dangling_symlinks=True)
        made.replace(target)


__all__ = ["MAX_SESSIONS", "Migration", "MigrationError", "Places"]
