"""Questions kept for a work, to ask again after a change and compare the answers.

Each has the answer that counts so far (``base``) and the newest one (``latest``). Whether the new one is better is
for the user to say; nothing here judges.

An answer on the workbench may have changed the project. The files it changed are kept as they were before (``start``),
so that asking again starts from there and does not find the work done.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...core.paths import user_works_dir
from ...domain.model.blocks import expand, from_named, from_stored
from ...domain.model.settings import SettingsError
from ...domain.model.work import DEFAULT_WORK, WORK_CHOICES, WorkError
from ...infrastructure.storage.work_checks import FileWorkChecks
from .settings import load_settings
from .work_agents import default_instructions
from .works import works_store

MAX_CHECKS = 20
MAX_CHECK_CHARS = 4_000
_MAX_ANSWER_CHARS = 20_000
_MAX_START_FILES, _MAX_START_CHARS = 50, 400_000
# What of a work has a say in its answers.
_PARTS = ("instructions", "blocks", "works", *WORK_CHOICES, "model", "effort")


def checks_store() -> FileWorkChecks:
    return FileWorkChecks(user_works_dir() / "checks")


def made_of(work_id: str, project_root: Path | None = None, seen: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What the work is made of now, or was when a conversation last saw it (``seen``)."""
    if work_id == DEFAULT_WORK:
        try:
            settings = load_settings(project_root)
        except SettingsError as exc:
            raise WorkError(str(exc)) from exc
        blocks, instructions = (seen or {}).get("blocks"), (seen or {}).get("instructions")
        return {
            "instructions": default_instructions(works_store()) if instructions is None else instructions,
            "blocks": sorted(from_stored(settings.tools.blocks) if blocks is None else expand(blocks)),
            "works": [],
            **{key: [] for key in WORK_CHOICES},
            "model": settings.llm.model, "effort": "",
        }
    now = {**works_store().get(work_id).__dict__, **(seen or {})}
    made = {name: list(now[name]) if isinstance(now[name], (list, tuple)) else now[name] for name in _PARTS}
    made["blocks"] = sorted(from_named(made["blocks"] or ()))
    return made


def begun_with(project: str, files: Mapping[str, bytes | None]) -> dict[str, Any] | None:
    """What a question starts from; None when nothing was changed or it is too much to keep."""
    try:
        texts = {name: None if data is None else data.decode("utf-8") for name, data in files.items()}
    except UnicodeDecodeError:
        return None
    if not texts or len(texts) > _MAX_START_FILES or sum(len(text or "") for text in texts.values()) > _MAX_START_CHARS:
        return None
    return {"project_id": project, "files": texts}


def answer_of(text: str, made: Mapping[str, Any], **details: Any) -> dict[str, Any]:
    return {"text": text[:_MAX_ANSWER_CHARS], "made": dict(made), **details}


class WorkChecks:
    def __init__(self) -> None:
        self._store = checks_store()

    def list(self, work_id: str) -> list[dict[str, Any]]:
        return self._store.load(work_id)

    def keep(
        self, work_id: str, prompt: str, answer: dict[str, Any] | None, start: dict[str, Any] | None = None,
    ) -> str:
        """Add a question; one that is there already stays as it is."""
        prompt = prompt.strip()
        if not prompt:
            raise WorkError("a test question needs a text")
        kept = ""

        def add(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
            nonlocal kept
            if (same := next((item for item in checks if item["prompt"] == prompt), None)) is not None:
                kept = same["id"]
                return checks
            if len(checks) >= MAX_CHECKS:
                raise coded(WorkError(f"a work has {MAX_CHECKS} test questions at most"), "error.work_checks_full", count=MAX_CHECKS)
            kept = uuid4().hex[:8]
            return [*checks, {"id": kept, "prompt": prompt, "base": answer, "latest": None, "error": "", "start": start}]

        self._store.change(work_id, add)
        return kept

    def _update(self, work_id: str, check_id: str, values: Mapping[str, Any]) -> None:
        self._store.change(work_id, lambda checks: [
            {**item, **values} if item["id"] == check_id else item for item in checks
        ])

    def answered(self, work_id: str, check_id: str, answer: dict[str, Any]) -> None:
        """The first answer is what later ones are compared with."""
        self._store.change(work_id, lambda checks: [
            {**item, "error": "", ("latest" if item.get("base") else "base"): answer} if item["id"] == check_id else item
            for item in checks
        ])

    def failed(self, work_id: str, check_id: str, reason: str) -> None:
        self._update(work_id, check_id, {"error": reason or "?"})

    def accept(self, work_id: str, check_id: str) -> None:
        """From now on the newest answer is the one that counts."""
        self._store.change(work_id, lambda checks: [
            {**item, "base": item["latest"], "latest": None} if item["id"] == check_id and item.get("latest") else item
            for item in checks
        ])

    def remove(self, work_id: str, check_id: str) -> None:
        self._store.change(work_id, lambda checks: [item for item in checks if item["id"] != check_id])


__all__ = ["MAX_CHECKS", "MAX_CHECK_CHARS", "WorkChecks", "answer_of", "begun_with", "checks_store", "made_of"]
