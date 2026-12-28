"""What another coding agent keeps on this computer, in terms that say nothing about its files."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

ItemKind = Literal["instructions", "permissions", "mcp", "hooks", "skills", "agents", "sessions"]
ITEM_KINDS: tuple[ItemKind, ...] = ("instructions", "permissions", "mcp", "hooks", "skills", "agents", "sessions")
# Where a rule or server goes: for every project, or for the open one.
Scope = Literal["user", "project"]


@dataclass(frozen=True)
class LeftOut:
    """Something found that Wright does not take over. ``reason`` is a code that interfaces explain."""

    what: str
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class ForeignRule:
    effect: Literal["allow", "ask", "deny"]
    # As its own tool writes it, for the person.
    text: str
    # For ``allow``: the command words, or the host. Other effects keep a rule in Wright's own words.
    command: str = ""
    host: str = ""
    rule: str = ""
    scope: Scope = "user"


@dataclass(frozen=True)
class ForeignSkill:
    name: str
    description: str
    # A folder to copy, or the text of a single file.
    folder: Path | None = None
    text: str = ""


@dataclass(frozen=True)
class ForeignAgentFile:
    name: str
    text: str


@dataclass(frozen=True)
class ForeignSession:
    path: Path
    title: str
    cwd: Path
    updated_at: float


@dataclass(frozen=True)
class ForeignSetup:
    root: Path
    instructions: str = ""
    rules: tuple[ForeignRule, ...] = ()
    servers: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    hooks: Mapping[str, Any] = field(default_factory=dict)
    skills: tuple[ForeignSkill, ...] = ()
    agents: tuple[ForeignAgentFile, ...] = ()
    sessions: tuple[ForeignSession, ...] = ()
    left_out: tuple[LeftOut, ...] = ()


@dataclass
class ForeignCall:
    id: str
    name: str
    arguments: dict[str, Any]
    output: str = ""
    ok: bool = True
    answered: bool = False
    started_at: float | None = None
    ended_at: float | None = None


@dataclass
class Said:
    """One message of a conversation. ``summary`` stands in for everything before it."""

    who: Literal["user", "assistant", "summary"]
    text: str = ""
    calls: list[ForeignCall] = field(default_factory=list)
    at: float | None = None
    # The person stopped the turn after this.
    stopped: bool = False


__all__ = [
    "ITEM_KINDS", "ForeignAgentFile", "ForeignCall", "ForeignRule", "ForeignSession", "ForeignSetup", "ForeignSkill",
    "ItemKind", "LeftOut", "Said", "Scope",
]
