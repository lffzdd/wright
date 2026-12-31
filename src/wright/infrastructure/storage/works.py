"""Works as Markdown files: ``works/<id>.md`` in the user's Wright home, over those that come with Wright.

The top of the file says what the work is made of, the text below is its instructions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from ...core.json_file import replace_text
from ...core.logger import get_logger
from ...core.open_files import once_free
from ...domain.model.blocks import from_named, named
from ...domain.model.work import (
    DEFAULT_WORK,
    MAX_FITTED_WORKS,
    MAX_STARTERS,
    MAX_WORK_DESCRIPTION_CHARS,
    MAX_WORK_ID_CHARS,
    MAX_WORK_INSTRUCTIONS_CHARS,
    MAX_WORK_NAME_CHARS,
    MAX_WORK_SOURCES,
    MAX_WORKS,
    WORK_CHOICES,
    WORK_COLORS,
    WORK_ID_RE,
    Starter,
    Work,
    WorkError,
)
from .frontmatter import FrontmatterError, parse_frontmatter

logger = get_logger(__name__)

_MAX_FILE_BYTES = 128_000


def _text(values: Mapping[str, Any], key: str, limit: int, default: str = "") -> str:
    value = values.get(key)
    if value is None:
        return default
    if not isinstance(value, (str, int, float)):
        raise WorkError(f"{key} must be a text")
    text = " ".join(str(value).split())
    if len(text) > limit:
        raise WorkError(f"{key} must not exceed {limit} characters (got {len(text)})")
    return text or default


def _starters(value: Any) -> tuple[Starter, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, Mapping) for item in value):
        raise WorkError("starters must be a list of title and prompt")
    found = [Starter(_text(item, "title", 80), str(item.get("prompt") or "").strip()[:4_000]) for item in value]
    return tuple(item for item in found if item.title and item.prompt)[:MAX_STARTERS]


def parse_work(work_id: str, text: str) -> Work:
    try:
        values, body = parse_frontmatter(text)
    except FrontmatterError as exc:
        raise WorkError(str(exc)) from exc
    blocks = values.get("blocks")
    if isinstance(blocks, str):
        blocks = blocks.replace(",", " ").split()
    if blocks is not None and not (isinstance(blocks, list) and all(isinstance(item, str) for item in blocks)):
        raise WorkError("blocks must be a list of block names")
    fitted = values.get("works") or []
    if not (isinstance(fitted, list) and all(isinstance(item, str) for item in fitted)):
        raise WorkError("works must be a list of ids of other works")
    choices = {key: values.get(key) or [] for key in WORK_CHOICES}
    for key, chosen in choices.items():
        if not (isinstance(chosen, list) and all(isinstance(item, str) for item in chosen)):
            raise WorkError(f"{key} must be a list of names")
    instructions = body.strip()
    if len(instructions) > MAX_WORK_INSTRUCTIONS_CHARS:
        raise WorkError(f"instructions must not exceed {MAX_WORK_INSTRUCTIONS_CHARS} characters (got {len(instructions)})")
    color = _text(values, "color", 20, "gray")
    return Work(
        id=work_id, name=_text(values, "name", MAX_WORK_NAME_CHARS, work_id),
        description=_text(values, "description", MAX_WORK_DESCRIPTION_CHARS), icon=_text(values, "icon", 40, "cube"),
        color=color if color in WORK_COLORS else "gray", instructions=instructions, model=_text(values, "model", 200),
        effort=_text(values, "effort", 20), blocks=None if blocks is None else from_named(blocks),
        works=tuple(dict.fromkeys(item for item in fitted if item != work_id))[:MAX_FITTED_WORKS],
        **{key: tuple(dict.fromkeys(chosen))[:MAX_WORK_SOURCES] for key, chosen in choices.items()},
        starters=_starters(values.get("starters")),
    )


def write_work(work: Work) -> str:
    values: dict[str, Any] = {"name": work.name}
    for key in ("description", "icon", "color", "model", "effort"):
        if value := getattr(work, key):
            values[key] = value
    if work.blocks is not None:
        values["blocks"] = list(named(work.blocks))
    if work.works:
        values["works"] = list(work.works)
    for key in WORK_CHOICES:
        if chosen := getattr(work, key):
            values[key] = list(chosen)
    if work.starters:
        values["starters"] = [{"title": item.title, "prompt": item.prompt} for item in work.starters]
    top = yaml.safe_dump(values, allow_unicode=True, sort_keys=False, width=1_000)
    return f"---\n{top}---\n\n{work.instructions.strip()}\n"


def _without_own(work: Work) -> Work:
    return replace(work, model="", effort="", **dict.fromkeys(WORK_CHOICES, ()))


def write_shared(work: Work, fitted: Sequence[Work] = ()) -> str:
    """One file to give to someone: the work, and in it the ones fitted into it that they do not have.

    Models and the choice of documents, servers and skills stay behind: which there are depends on whose computer it is.
    """
    text = write_work(_without_own(work))
    if not fitted:
        return text
    values, body = parse_frontmatter(text)
    values["includes"] = {item.id: write_work(_without_own(replace(item, works=()))) for item in fitted}
    top = yaml.safe_dump(values, allow_unicode=True, sort_keys=False, width=1_000)
    return f"---\n{top}---\n\n{body.strip()}\n"


def parse_shared(text: str) -> tuple[Work, tuple[Work, ...]]:
    work = parse_work("shared", text)
    includes = parse_frontmatter(text)[0].get("includes") or {}
    if not isinstance(includes, Mapping) or not all(isinstance(item, str) for item in includes.values()):
        raise WorkError("includes must hold the text of other works")
    fitted = tuple(parse_work(str(name), item) for name, item in includes.items() if name in work.works)
    return _without_own(work), tuple(_without_own(replace(item, works=())) for item in fitted)


def _read(path: Path) -> Work:
    try:
        if path.is_symlink() or not path.is_file():
            raise WorkError("not a regular file")
        if path.stat().st_size > _MAX_FILE_BYTES:
            raise WorkError("the file is too large")
        return parse_work(path.stem, once_free(lambda: path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError) as exc:
        raise WorkError(f"cannot read the file: {exc}") from exc


def _valid(work_id: str) -> bool:
    return len(work_id) <= MAX_WORK_ID_CHARS and WORK_ID_RE.fullmatch(work_id) is not None


class FileWorks:
    def __init__(self, directory: Path, builtin: Path, order: Sequence[str] = ()) -> None:
        self._directory, self._builtin, self._order = directory, builtin, tuple(order)

    def all(self) -> list[Work]:
        """Without the default, which is not one of them to pick from: it is there where no work is."""
        ready = {path.stem for path in self._builtin.glob("*.md")}
        try:
            own = {path.stem for path in self._directory.glob("*.md") if _valid(path.stem)}
        except OSError:
            own = set()
        found = []
        for work_id in sorted((ready | own) - {DEFAULT_WORK})[:MAX_WORKS]:
            try:
                found.append(self.get(work_id))
            except WorkError as exc:
                logger.warning("work %s cannot be used: %s", work_id, exc)
        rank = {name: place for place, name in enumerate(self._order)}
        return sorted(found, key=lambda work: (not work.builtin, rank.get(work.id, len(rank)), work.name.lower()))

    def get(self, work_id: str) -> Work:
        if not _valid(work_id):
            raise WorkError(f"no such work: {work_id}")
        own, ready = self._directory / f"{work_id}.md", self._builtin / f"{work_id}.md"
        if own.exists():
            return replace(_read(own), builtin=ready.exists(), changed=ready.exists())
        if ready.exists():
            return replace(_read(ready), builtin=True)
        raise WorkError(f"no such work: {work_id}")

    def shipped(self, work_id: str) -> Work | None:
        """One that comes with Wright, as it came."""
        ready = self._builtin / f"{work_id}.md"
        return replace(_read(ready), builtin=True) if _valid(work_id) and ready.exists() else None

    def save(self, work: Work) -> Work:
        if not _valid(work.id):
            raise WorkError(f"not a usable id: {work.id}")
        text = write_work(work)
        made = parse_work(work.id, text)
        ready = self._builtin / f"{work.id}.md"
        if ready.exists() and made == _read(ready):
            # As it came, so it is Wright's again and changes with a new version.
            self.delete(work.id)
            return self.get(work.id)
        self._directory.mkdir(parents=True, exist_ok=True)
        replace_text(self._directory / f"{work.id}.md", text, mode=0o644)
        return self.get(work.id)

    def delete(self, work_id: str) -> None:
        if not _valid(work_id):
            raise WorkError(f"no such work: {work_id}")
        (self._directory / f"{work_id}.md").unlink(missing_ok=True)


__all__ = ["FileWorks", "parse_shared", "parse_work", "write_shared", "write_work"]
