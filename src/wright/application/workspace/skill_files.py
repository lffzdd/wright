"""Project and user skill files.

Skills are the stored instructions the agent catalog can load. Writes go through
the skill store, which checks the id and refuses paths outside the directory.
A model tool is not given this writer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from ...core.paths import (
    project_id,
    project_skills_dir,
    skill_directories,
    user_skills_dir,
)
from ...domain.gateway.skills import ISkillStore
from ...domain.model.skills import SkillNotFoundError, SkillStoreError

Scope = Literal["project", "user"]


class SkillFileError(ValueError):
    pass


def list_skills(project_root: Path, store: ISkillStore) -> dict[str, Any]:
    directories = skill_directories(project_root)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for scope, directory in (("project", directories[0]), ("user", directories[1])):
        definitions, errors = store.scan(directory)
        for definition in definitions:
            identifier = definition.meta.id
            rows.append({
                **_public(definition),
                "scope": scope,
                "shadowed": identifier in seen,
            })
            seen.add(identifier)
        for error in errors:
            rows.append({"scope": scope, "error": error})
    return {
        "project_id": project_id(project_root),
        "skills": rows,
        "note": "allowed-tools is a suggestion. It does not grant permission.",
    }


def get_skill(project_root: Path, store: ISkillStore, skill_id: str) -> dict[str, Any]:
    definition, scope = _load(project_root, store, skill_id)
    return {**_public(definition), "scope": scope, "body": definition.body}


def save_skill(
    project_root: Path,
    store: ISkillStore,
    skill_id: str,
    *,
    scope: Scope,
    description: str,
    body: str,
    allowed_tools: list[str] | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    directory = _directory(project_root, scope)
    try:
        normalized = store.normalize_id(skill_id)
        path = store.file_path(directory, normalized)
    except SkillStoreError as exc:
        raise SkillFileError(str(exc)) from exc
    if path.is_file() and not confirm:
        raise SkillFileError("confirmation is required to replace an existing skill")
    try:
        written = store.write(
            directory,
            normalized,
            name=normalized,
            description=description,
            body=body,
            allowed_tools=allowed_tools,
        )
        definition = store.load(written, normalized)
    except SkillStoreError as exc:
        raise SkillFileError(str(exc)) from exc
    return {**_public(definition), "scope": scope, "body": definition.body}


def delete_skill(project_root: Path, store: ISkillStore, skill_id: str, *, scope: Scope, confirm: bool) -> dict[str, Any]:
    if not confirm:
        raise SkillFileError("confirmation is required")
    directory = _directory(project_root, scope)
    try:
        normalized = store.normalize_id(skill_id)
        path = store.file_path(directory, normalized)
    except SkillStoreError as exc:
        raise SkillFileError(str(exc)) from exc
    if path.is_symlink() or path.parent.is_symlink():
        raise SkillFileError("refusing to delete a symlinked skill")
    if not path.is_file():
        raise SkillFileError("skill was not found")
    path.unlink()
    parent = path.parent
    if parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
    return {"id": normalized, "scope": scope, "deleted": True}


def _directory(project_root: Path, scope: str) -> Path:
    if scope == "project":
        return project_skills_dir(project_root)
    if scope == "user":
        return user_skills_dir()
    raise SkillFileError("scope must be project or user")


def _load(project_root: Path, store: ISkillStore, skill_id: str):
    last: Exception | None = None
    for scope, directory in (
        ("project", project_skills_dir(project_root)),
        ("user", user_skills_dir()),
    ):
        try:
            path = store.file_path(directory, skill_id)
        except SkillStoreError as exc:
            raise SkillFileError(str(exc)) from exc
        if not path.is_file():
            continue
        try:
            return store.load(path, store.normalize_id(skill_id)), scope
        except (SkillStoreError, SkillNotFoundError) as exc:
            last = exc
    if last is not None:
        raise SkillFileError(str(last)) from last
    raise SkillFileError("skill was not found")


def _public(definition: Any) -> dict[str, Any]:
    meta = definition.meta.to_dict()
    meta.pop("path", None)
    meta.pop("skill_root", None)
    return meta


__all__ = ["SkillFileError", "delete_skill", "get_skill", "list_skills", "save_skill"]
