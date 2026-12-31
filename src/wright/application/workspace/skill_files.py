"""The skills of a project and of the user, as files a person manages.

Skills are the stored instructions the agent catalog can load. A skill is shown
and edited as the text of its ``SKILL.md``, so nothing in it is lost and one that
does not load can be repaired. Writes go through the skill store, which checks
the id and refuses paths outside the directory. A model tool is not given this
writer.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any, Literal

from ...core.paths import (
    builtin_skills_dir,
    project_id,
    project_skills_dir,
    user_skills_dir,
)
from ...domain.gateway.skills import ISkillStore
from ...domain.model.skills import (
    SkillMeta,
    SkillNotFoundError,
    SkillStoreError,
)
from ..skills.catalog import EnabledSkills

Scope = Literal["project", "user"]
# How many of the other files of a skill are named.
MAX_LISTED_FILES = 50


class SkillFileError(ValueError):
    pass


class SkillConflict(SkillFileError):
    """The file is not what the person was looking at."""


def list_skills(project_root: Path, store: ISkillStore, switches: EnabledSkills) -> dict[str, Any]:
    """Every skill the project can use, where it comes from and whether the model is offered it."""
    off, here = switches.disabled(), switches.off_here()
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for scope, directory in _directories(project_root).items():
        definitions, problems = store.scan(directory)
        for definition in definitions:
            rows.append(_row(definition.id, scope, off, seen, description=definition.meta.description))
        broken = store.broken(directory)
        rows += [
            _row(skill_id, scope, off, set(), description="", error=reason) for skill_id, reason in broken.items()
        ]
        if scope == "project":
            rows += [
                _row(meta.id, "shared", off, seen, description=meta.description)
                for meta in _shared(project_root, switches) if meta.id not in seen
            ]
        # What is left has no file to open, such as a folder without SKILL.md.
        errors += [text for text in problems if not any(f" {skill_id}: " in text for skill_id in broken)]
    rows += [
        _row(meta.id, "plugin", off, set(), description=meta.description)
        for meta in switches.all_metas() if ":" in meta.id
    ]
    for row in rows:
        row["off_here"] = row["id"] in here
    rows.sort(key=lambda row: (_ORDER.index(row["scope"]), row["id"]))
    return {"project_id": project_id(project_root), "skills": rows, "errors": errors}


def get_skill(
    project_root: Path, store: ISkillStore, switches: EnabledSkills, skill_id: str, scope: str,
) -> dict[str, Any]:
    path = _path(project_root, store, switches, skill_id, scope)
    return {"id": skill_id, "scope": scope, **_contents(store, path)}


def save_skill(
    project_root: Path,
    store: ISkillStore,
    skill_id: str,
    *,
    scope: Scope,
    description: str = "",
    body: str = "",
    text: str | None = None,
    expected_revision: str | None = None,
) -> dict[str, Any]:
    """Write a skill from its whole ``text``, or a new one from ``description`` and ``body``.

    Without ``expected_revision`` the skill must not exist yet.
    """
    directory = _writable(project_root, scope)
    try:
        path = store.file_path(directory, skill_id)
        if path.is_file():
            if expected_revision is None:
                raise SkillConflict(f"there is a skill named {skill_id} already")
            if _revision(store.read(path)) != expected_revision:
                raise SkillConflict("the skill changed on disk; open it again")
        elif expected_revision is not None:
            raise SkillConflict("the skill was removed meanwhile")
        if text is None:
            path = store.write(directory, skill_id, name=skill_id, description=description, body=body)
        else:
            path = store.write_text(directory, skill_id, text)
        return {"id": skill_id, "scope": scope, **_contents(store, path)}
    except SkillStoreError as exc:
        raise SkillFileError(str(exc)) from exc


def delete_skill(project_root: Path, store: ISkillStore, skill_id: str, *, scope: Scope, confirm: bool) -> dict[str, Any]:
    """Remove the folder of a skill, with the files it brought along."""
    if not confirm:
        raise SkillFileError("confirmation is required")
    directory = _writable(project_root, scope)
    folder = directory / skill_id
    try:
        path = store.file_path(directory, skill_id)
    except SkillStoreError as exc:
        raise SkillFileError(str(exc)) from exc
    if folder.is_symlink() or (folder / "SKILL.md").is_symlink():
        raise SkillFileError("refusing to delete a symlinked skill")
    if not path.is_file():
        raise SkillFileError("skill was not found")
    shutil.rmtree(folder)
    return {"id": skill_id, "scope": scope, "deleted": True}


_ORDER = ("project", "shared", "user", "plugin", "builtin")


def _directories(project_root: Path) -> dict[str, Path]:
    """In the order of precedence, as the agent looks them up."""
    return {"project": project_skills_dir(project_root), "user": user_skills_dir(), "builtin": builtin_skills_dir()}


def _shared(project_root: Path, switches: EnabledSkills) -> list[SkillMeta]:
    """The skills in folders for coding agents in general, ``.claude`` and ``.agents``."""
    root, own = project_root.expanduser().resolve(), project_skills_dir(project_root)
    return [
        meta for meta in switches.all_metas()
        if ":" not in meta.id and meta.path is not None and meta.path.is_relative_to(root) and not meta.path.is_relative_to(own)
        and not any(meta.path.is_relative_to(folder) for folder in (user_skills_dir(), builtin_skills_dir()))
    ]


def _writable(project_root: Path, scope: str) -> Path:
    if scope not in {"project", "user"}:
        raise SkillFileError("scope must be project or user")
    return _directories(project_root)[scope]


def _path(project_root: Path, store: ISkillStore, switches: EnabledSkills, skill_id: str, scope: str) -> Path:
    if scope == "plugin":
        path = next((meta.path for meta in switches.all_metas() if ":" in meta.id and meta.id == skill_id), None)
    elif scope == "shared":
        path = next((meta.path for meta in _shared(project_root, switches) if meta.id == skill_id), None)
    elif directory := _directories(project_root).get(scope):
        try:
            path = store.file_path(directory, skill_id)
        except SkillStoreError as exc:
            raise SkillFileError(str(exc)) from exc
    else:
        raise SkillFileError("scope must be project, shared, user, plugin or builtin")
    if path is None or not path.is_file():
        raise SkillFileError("skill was not found")
    return path


def _contents(store: ISkillStore, path: Path) -> dict[str, Any]:
    try:
        text = store.read(path)
    except (SkillStoreError, SkillNotFoundError) as exc:
        raise SkillFileError(str(exc)) from exc
    folder = path.parent
    # A command is a file of its own; those beside it are other commands.
    files = sorted(
        item.relative_to(folder).as_posix() for item in folder.rglob("*") if item != path and item.is_file()
    ) if path.name == "SKILL.md" else []
    return {
        "text": text, "revision": _revision(text), "path": str(path),
        "files": files[:MAX_LISTED_FILES], "file_count": len(files),
    }


def _revision(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _row(
    skill_id: str, scope: str, off: frozenset[str], seen: set[str], *, description: str, error: str = "",
) -> dict[str, Any]:
    row = {
        "id": skill_id, "scope": scope, "description": description, "error": error,
        # Another skill of the same name is used in its place.
        "shadowed": skill_id in seen,
        "enabled": skill_id not in off,
    }
    seen.add(skill_id)
    return row


__all__ = ["SkillConflict", "SkillFileError", "delete_skill", "get_skill", "list_skills", "save_skill"]
