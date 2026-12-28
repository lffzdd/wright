"""Reading files of other tools: a part that cannot be read is said to be left out, and nothing is written."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ...domain.model.claude_hooks import read_claude_hooks
from ...domain.model.migration import ForeignSkill, LeftOut
from ...domain.model.skills import MAX_SKILL_DESCRIPTION_CHARS
from ..storage.plugin_files import read_agent_files

# As in Codex: older conversations are seldom taken up again.
MAX_SESSION_AGE = 30 * 24 * 60 * 60.0
MAX_SESSIONS = 50
_END_BYTES = 256 * 1024
_IMPORT = re.compile(r"(?m)(^|(?<=\s))@(?![~/])((?:\./|\.\./)*[\w][\w./-]*)")


def read_json(path: Path, left: list[LeftOut]) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        left.append(LeftOut(path.name, "unreadable", str(exc)))
        return {}
    return value if isinstance(value, dict) else {}


def instructions_text(path: Path) -> str:
    """The text, with files it imports by a relative path named by their full one."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""

    def full(match: re.Match[str]) -> str:
        target = path.parent / match[2]
        return f"{match[1]}@{target.resolve()}" if target.is_file() else match[0]

    return _IMPORT.sub(full, text)


def recent_files(root: Path, pattern: str) -> list[tuple[Path, float]]:
    """The newest first."""
    found: list[tuple[Path, float]] = []
    if root.is_dir():
        for path in root.glob(pattern):
            try:
                changed = path.stat().st_mtime
            except OSError:
                continue
            if time.time() - changed <= MAX_SESSION_AGE:
                found.append((path, changed))
    return sorted(found, key=lambda item: -item[1])[:MAX_SESSIONS * 4]


def ends_of(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The records at the start and at the end of a file with one on each line; the files can be huge."""
    with path.open("rb") as file:
        head = file.read(_END_BYTES)
        size = file.seek(0, 2)
        tail = b""
        if size > len(head):
            file.seek(max(len(head), size - _END_BYTES))
            tail = file.read()
    return list(_records(head)), list(_records(tail))


def _records(data: bytes) -> Iterator[dict[str, Any]]:
    for line in data.split(b"\n"):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def seconds(stamp: object) -> float | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def usable_hooks(events: object, left: list[LeftOut]) -> dict[str, Any]:
    """The events all of whose hooks can run here: one that cannot would make the whole file unusable."""
    usable: dict[str, Any] = {}
    for event, rows in events.items() if isinstance(events, Mapping) else ():
        found, problems = read_claude_hooks({event: rows})
        if problems:
            left.append(LeftOut(f"hooks: {event}", "hook", problems[0]))
        elif found:
            usable[str(event)] = rows
    return usable


def markdown(meta: Mapping[str, Any], body: str) -> str:
    head = yaml.safe_dump(dict(meta), allow_unicode=True, sort_keys=False, width=10_000)
    return f"---\n{head}---\n\n{body.strip()}\n"


def foreign_skills(root: Path, left: list[LeftOut]) -> tuple[list[ForeignSkill], list[tuple[str, str]]]:
    """The skills, commands and subagents in the folders that Claude Code gave their layout."""
    skills: list[ForeignSkill] = []
    found, agents, problems = read_agent_files(root, root)
    for item in found:
        path = item.meta.path
        if path is not None and path.name == "SKILL.md":
            skills.append(ForeignSkill(item.meta.id, item.meta.description, folder=path.parent))
        else:
            skills.append(ForeignSkill(item.meta.id, item.meta.description, text=markdown(
                {"name": item.meta.id, "description": item.meta.description[:MAX_SKILL_DESCRIPTION_CHARS]}, item.body,
            )))
    known = {item.name for item in skills}
    for folder in sorted((root / "skills").iterdir()) if (root / "skills").is_dir() else ():
        # Installers link to a folder of their own, which the reader does not follow.
        if folder.is_symlink() and folder.name not in known and (folder / "SKILL.md").is_file():
            skills.append(ForeignSkill(folder.name, "", folder=folder.resolve()))
            problems = [text for text in problems if not text.startswith(f"skill {folder.name}:")]
    texts: list[tuple[str, str]] = []
    for entry in agents:
        definition = entry.definition
        if definition is None:
            continue
        meta: dict[str, Any] = {"name": definition.name, "description": definition.description}
        if definition.tools is not None:
            meta["tools"] = list(definition.tools)
        texts.append((definition.name, markdown(meta, definition.instructions)))
    left += [LeftOut(text.partition(":")[0], "unusable", text.partition(":")[2].strip()) for text in problems]
    return skills, texts


__all__ = [
    "MAX_SESSIONS", "ends_of", "foreign_skills", "instructions_text", "markdown", "read_json", "recent_files", "seconds",
    "usable_hooks",
]
