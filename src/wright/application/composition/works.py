"""The works a person can start a conversation with, and what the workbench does to them."""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...core.paths import builtin_works_dir, user_works_dir
from ...core.preferences import preference_value
from ...domain.model.blocks import (
    AGENTS,
    BLOCK_IDS,
    DEFAULT_LAYOUT,
    INSTRUCTIONS,
    PRESETS,
    RETIRED,
    BlockPlace,
    expand,
    read_layout,
    saved_sets,
    written_layout,
)
from ...domain.model.work import (
    DEFAULT_WORK,
    MAX_WORK_DESCRIPTION_CHARS,
    MAX_WORK_INSTRUCTIONS_CHARS,
    MAX_WORK_NAME_CHARS,
    MAX_WORK_SOURCES,
    WORK_CHOICES,
    WORK_COLORS,
    WORK_ID_RE,
    Starter,
    Work,
    WorkError,
)
from ...domain.prompt import LASTING_RULES, RULES_ALONE
from ...infrastructure.storage.work_checks import FileWorkChecks
from ...infrastructure.storage.work_layouts import WorkLayouts
from ...infrastructure.storage.works import FileWorks, parse_shared, write_shared
from ...infrastructure.tools.work_tools import suggest_instructions_tool
from ...utils.token_counter import estimate_tokens, estimate_tools_tokens
from .settings import settings_service
from .work_agents import fitted_works, instruction_tokens, mention_tokens

_ORDER = ("coding", "ask", "review", "writing")
_ADOPTING = threading.Lock()


def works_store(language: str = "") -> FileWorks:
    """``language``: of those that come with Wright; that of the interface by default."""
    return FileWorks(
        user_works_dir(), builtin_works_dir(language or str(preference_value("interface_language") or "en")), _ORDER,
    )


def work_layouts() -> WorkLayouts:
    return WorkLayouts(user_works_dir() / "layouts.json")


def layout_view(stored: Sequence[str], start: Sequence[str] = DEFAULT_LAYOUT) -> dict[str, Any]:
    """Where each block is shown, column by column. ``start``: the arrangement it can go back to."""
    layout = read_layout(stored)
    return {
        "layout": [[asdict(place) for place in column] for column in layout],
        "own_layout": layout != read_layout(start),
    }


def stored_layout(columns: Sequence[Sequence[BlockPlace]]) -> tuple[str, ...]:
    return written_layout(read_layout(written_layout(columns)))


def _shared_layout() -> tuple[str, ...]:
    return tuple(settings_service(None).load().tools.block_layout)


def _proposing_tokens() -> int:
    """What the tool costs with which a work proposes changes to its instructions."""
    tool = suggest_instructions_tool(lambda: ("", ""))
    schema = {"name": tool.name, "description": tool.description, "parameters": tool.parameters}
    return estimate_tools_tokens([schema]) + estimate_tokens(LASTING_RULES + RULES_ALONE)


def _view(work: Work, shipped: Work | None = None) -> dict[str, Any]:
    # The default does not propose changes to its own.
    proposing = _proposing_tokens() if work.id != DEFAULT_WORK else 0
    return {
        "id": work.id, "name": work.name, "description": work.description, "icon": work.icon, "color": work.color,
        "instructions": work.instructions, "instruction_tokens": instruction_tokens(work) + proposing,
        "model": work.model, "effort": work.effort, "blocks": None if work.blocks is None else list(work.blocks),
        "works": list(work.works), **{key: list(getattr(work, key)) for key in WORK_CHOICES}, "mention_tokens": mention_tokens(work),
        "starters": [{"title": item.title, "prompt": item.prompt} for item in work.starters],
        "builtin": work.builtin, "changed": work.changed,
        # As they came with Wright, to go back to.
        "ready_instructions": shipped.instructions if shipped else None,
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
        try:
            default = self._works.get(DEFAULT_WORK)
        except WorkError:
            default = Work(id=DEFAULT_WORK, name="Wright", builtin=True)
        layouts = self._layouts()
        return {
            "works": [self._seen(work, layouts) for work in self._works.all()], "default": self._seen(default, layouts),
        }

    def _layouts(self) -> dict[str, tuple[str, ...]]:
        shared = _shared_layout()
        # That of the default is a setting, like its blocks.
        return {**work_layouts().all(shared), DEFAULT_WORK: shared}

    def _seen(self, work: Work, layouts: Mapping[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
        layouts = layouts or self._layouts()
        # The default goes back to how Wright came, every other one to how the default is arranged now.
        start = DEFAULT_LAYOUT if work.id == DEFAULT_WORK else layouts[DEFAULT_WORK]
        return {**_view(work, self._works.shipped(work.id)), **layout_view(layouts.get(work.id, layouts[""]), start)}

    def _arrange(self, work_id: str, columns: Sequence[Sequence[BlockPlace]] | None) -> None:
        """Show the blocks of this preset in these places. None is as in the default."""
        shared = _shared_layout()
        work_layouts().put(work_id, shared if columns is None else stored_layout(columns), shared)

    def adopt_block_sets(self) -> None:
        """Named sets of blocks were a second kind of work. The user's become works; what a variable gives stays as it is."""
        with _ADOPTING:
            service = settings_service(None)
            settings = service.load()
            if settings.sources.get("tools.block_sets") != "user":
                return
            there = {(work.name, work.blocks) for work in self._works.all()}
            for name, ids in saved_sets(settings.tools.block_sets).items():
                short = name[:MAX_WORK_NAME_CHARS].strip()
                if (short, ids) not in there:
                    self.save(None, {"name": short, "blocks": list(ids)})
            # Only once all of them are files.
            service.update("user", "tools.block_sets", None)

    def save(self, work_id: str | None, values: Mapping[str, Any]) -> dict[str, Any]:
        """Write a new work, or change an old one by the fields given."""
        values = dict(values)
        arranged, columns = "layout" in values, values.pop("layout", None)
        try:
            if work_id is None:
                taken = {work.id for work in self._works.all()} | {DEFAULT_WORK}
                before = Work(id=_new_id(str(values.get("name") or ""), taken), name="", blocks=(INSTRUCTIONS,))
            else:
                before = self._works.get(work_id)
            if work_id == DEFAULT_WORK:
                # The rest of the default is in the settings.
                values = {key: value for key, value in values.items() if key == "instructions"}
            # Where the blocks are shown is no change of the preset.
            made = self._works.save(_changed(before, values)) if values or work_id is None else before
            # A new one is shown as the default is arranged while it is made, and begins with that.
            if made.id != DEFAULT_WORK and (arranged or work_id is None):
                self._arrange(made.id, columns)
            return self._seen(made)
        except WorkError as exc:
            raise coded(exc, "error.work", reason=str(exc)) from exc

    def drafted(self, work_id: str, values: Mapping[str, Any]) -> Work:
        """The work with changes that are not saved. An id that no work has is for one that is being made."""
        try:
            if WORK_ID_RE.fullmatch(work_id):
                before = self._works.get(work_id)
            else:
                before = Work(id=work_id, name="", blocks=(INSTRUCTIONS,))
            return _changed(before, values)
        except WorkError as exc:
            raise coded(exc, "error.work", reason=str(exc)) from exc

    def preview(self, work_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
        return self._seen(self.drafted(work_id, values))

    def share(self, work_id: str) -> dict[str, str]:
        """The work as one file to give to someone."""
        try:
            work = self._works.get(work_id)
        except WorkError as exc:
            raise coded(exc, "error.work", reason=str(exc)) from exc
        # Everyone has those that come with Wright, as long as they are as they came.
        own = [item for item in fitted_works(self._works, work) if not item.builtin or item.changed]
        file_name = re.sub(r"[^\w -]+", "_", work.name).strip() or work.id
        return {"file_name": f"{file_name}.md", "text": write_shared(work, own)}

    def _shared(self, text: str) -> tuple[Work, tuple[Work, ...], list[str]]:
        """The work in a file, the ones that come with it, and the ids of those that are nowhere to be found."""
        work, included = parse_shared(text)
        known = {item.id for item in included} | {item.id for item in self._works.all() if item.builtin}
        missing = [item for item in work.works if item not in known]
        return replace(work, works=tuple(item for item in work.works if item in known)), included, missing

    def read_shared(self, text: str) -> dict[str, Any]:
        """What a file would bring, to look at before it is taken in."""
        try:
            work, included, missing = self._shared(text)
        except WorkError as exc:
            raise coded(exc, "error.work", reason=str(exc)) from exc
        return {"work": _view(work), "includes": [_view(item) for item in included], "missing": missing}

    def take_shared(self, text: str) -> dict[str, Any]:
        """Add the work in a file. It never takes the place of one that is there."""
        try:
            work, included, _ = self._shared(text)
            there = self._works.all()
            taken = {item.id for item in there} | {DEFAULT_WORK}
            named: dict[str, str] = {}
            for item in included:
                # The same one again, as when two works that share it are taken in.
                same = next((old.id for old in there if replace(item, id=old.id, builtin=old.builtin, changed=old.changed) == old), "")
                named[item.id] = same or _new_id(item.name, taken)
                taken.add(named[item.id])
                if not same:
                    self._works.save(replace(item, id=named[item.id]))
            fitted = tuple(named.get(item, item) for item in work.works)
            made = self._works.save(replace(work, id=_new_id(work.name, taken), works=fitted))
        except WorkError as exc:
            raise coded(exc, "error.work", reason=str(exc)) from exc
        return {**self.describe(), "id": made.id}

    def delete(self, work_id: str) -> dict[str, Any]:
        self._works.delete(work_id)
        if all(work.id != work_id for work in self._works.all()):
            FileWorkChecks(user_works_dir() / "checks").delete(work_id)
            work_layouts().put(work_id, None, _shared_layout())
        return self.describe()


def _changed(work: Work, values: Mapping[str, Any]) -> Work:
    def text(key: str, limit: int) -> str:
        return " ".join(str(values.get(key, getattr(work, key)) or "").split())[:limit]

    blocks: Sequence[str] | None = values.get("blocks", work.blocks)
    if blocks is not None and (unknown := [name for name in blocks if name not in {*BLOCK_IDS, *PRESETS, *RETIRED}]):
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
    choices = {
        key: tuple(dict.fromkeys(str(item) for item in values.get(key, getattr(work, key)) or ()))[:MAX_WORK_SOURCES]
        for key in WORK_CHOICES
    }
    color = text("color", 20)
    name = text("name", MAX_WORK_NAME_CHARS)
    if not name:
        raise WorkError("a work needs a name")
    return Work(
        id=work.id, name=name, description=text("description", MAX_WORK_DESCRIPTION_CHARS), icon=text("icon", 40) or "cube",
        color=color if color in WORK_COLORS else "gray", instructions=instructions, model=text("model", 200),
        effort=text("effort", 20), blocks=None if blocks is None else expand(blocks), works=works,
        starters=starters, **choices,
    )


__all__ = ["WorkSettings", "layout_view", "stored_layout", "work_layouts", "works_store"]
