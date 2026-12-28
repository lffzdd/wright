"""The works a person can start a conversation with, and what the workbench does to them."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...core.paths import builtin_works_dir, user_works_dir
from ...core.preferences import preference_value
from ...domain.model.blocks import AGENTS, BLOCK_IDS, PRESETS, expand
from ...domain.model.work import (
    DEFAULT_WORK,
    MAX_WORK_DESCRIPTION_CHARS,
    MAX_WORK_INSTRUCTIONS_CHARS,
    MAX_WORK_NAME_CHARS,
    WORK_COLORS,
    Starter,
    Work,
    WorkError,
)
from ...infrastructure.storage.works import FileWorks
from ...utils.token_counter import estimate_tokens

_ORDER = ("coding", "ask", "review", "writing")


def works_store(language: str = "") -> FileWorks:
    """``language``: of those that come with Wright; that of the interface by default."""
    return FileWorks(
        user_works_dir(), builtin_works_dir(language or str(preference_value("interface_language") or "en")), _ORDER,
    )


def _view(work: Work) -> dict[str, Any]:
    return {
        "id": work.id, "name": work.name, "description": work.description, "icon": work.icon, "color": work.color,
        "instructions": work.instructions, "instruction_tokens": estimate_tokens(work.instructions) if work.instructions else 0,
        "model": work.model, "effort": work.effort, "blocks": None if work.blocks is None else list(work.blocks),
        "works": list(work.works), "mention_tokens": estimate_tokens(f"- {work.name}: {work.description}"),
        "starters": [{"title": item.title, "prompt": item.prompt} for item in work.starters],
        "builtin": work.builtin, "changed": work.changed,
    }


def _new_id(name: str, taken: set[str]) -> str:
    base = "-".join(re.findall(r"[a-z0-9]+", name.lower()))[:40].strip("-")
    if not base or base == DEFAULT_WORK:
        base = f"work-{uuid4().hex[:8]}"
    found, count = base, 2
    while found in taken:
        found, count = f"{base}-{count}", count + 1
    return found


class WorkSettings:
    def __init__(self, language: str = "") -> None:
        self._works = works_store(language)

    def describe(self) -> dict[str, Any]:
        return {"works": [_view(work) for work in self._works.all()]}

    def save(self, work_id: str | None, values: Mapping[str, Any]) -> dict[str, Any]:
        """Write a new work, or change an old one by the fields given."""
        try:
            if work_id is None:
                taken = {work.id for work in self._works.all()} | {DEFAULT_WORK}
                before = Work(id=_new_id(str(values.get("name") or ""), taken), name="", blocks=())
            else:
                before = self._works.get(work_id)
            return _view(self._works.save(_changed(before, values)))
        except WorkError as exc:
            raise coded(exc, "error.work", reason=str(exc)) from exc

    def delete(self, work_id: str) -> dict[str, Any]:
        self._works.delete(work_id)
        return self.describe()


def _changed(work: Work, values: Mapping[str, Any]) -> Work:
    def text(key: str, limit: int) -> str:
        return " ".join(str(values.get(key, getattr(work, key)) or "").split())[:limit]

    blocks: Sequence[str] | None = values.get("blocks", work.blocks)
    if blocks is not None and (unknown := [name for name in blocks if name not in {*BLOCK_IDS, *PRESETS}]):
        raise WorkError(f"unknown block: {unknown[0]}")
    instructions = str(values.get("instructions", work.instructions) or "").strip()
    if len(instructions) > MAX_WORK_INSTRUCTIONS_CHARS:
        raise WorkError(f"instructions must not exceed {MAX_WORK_INSTRUCTIONS_CHARS} characters")
    starters = work.starters
    if "starters" in values:
        given = values["starters"] or ()
        starters = tuple(
            Starter(title.strip()[:80], prompt.strip()[:4_000]) for item in given
            if (title := str(item.get("title") or "")).strip() and (prompt := str(item.get("prompt") or "")).strip()
        )
    works = tuple(str(name) for name in values.get("works", work.works) or ())
    if blocks is not None and works and AGENTS not in expand(blocks):
        # Other works are started as subagents, so one comes and goes with the other.
        if "works" in values:
            blocks = [*blocks, AGENTS]
        else:
            works = ()
    color = text("color", 20)
    name = text("name", MAX_WORK_NAME_CHARS)
    if not name:
        raise WorkError("a work needs a name")
    return Work(
        id=work.id, name=name, description=text("description", MAX_WORK_DESCRIPTION_CHARS), icon=text("icon", 40) or "cube",
        color=color if color in WORK_COLORS else "gray", instructions=instructions, model=text("model", 200),
        effort=text("effort", 20), blocks=None if blocks is None else expand(blocks), works=works,
        starters=starters,
    )


__all__ = ["WorkSettings", "works_store"]
