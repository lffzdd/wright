"""Register, select, and forget project directories.

Unregistering a project removes the registry entry only. The directory,
session checkpoints, and task database stay where they are.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ...common.errors import coded
from ...core.paths import chat_dir, project_id
from ...core.true_paths import resolved as resolved_path
from ...core.workspace_registry import (
    changing_registry,
    identity_for,
    load_registry,
)


class WorkspaceCatalogError(ValueError):
    pass


def _not_registered() -> WorkspaceCatalogError:
    return coded(WorkspaceCatalogError("workspace is not registered"), "error.project_unlisted")


class WorkspaceCatalog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path

    def list_projects(self) -> dict[str, object]:
        data = load_registry(self.path)
        selected = data.get("selected_project_id")
        chat = project_id(chat_dir())
        projects = []
        for item in data["projects"]:
            root = Path(str(item.get("root", "")))
            projects.append({
                **item,
                "exists": root.is_dir(),
                "selected": item.get("project_id") == selected,
                # Its name is for the interface to say, in its language.
                "chat": item.get("project_id") == chat,
            })
        return {"selected_project_id": selected, "projects": projects}

    def register(self, root: Path) -> dict[str, object]:
        resolved = resolved_path(root)
        if not resolved.is_dir():
            raise coded(
                WorkspaceCatalogError("workspace directory does not exist"),
                "error.directory_missing", path=resolved,
            )
        identifier = identity_for(resolved)
        with changing_registry(self.path) as data:
            projects = data["projects"]
            existing = next((item for item in projects if item.get("project_id") == identifier), None)
            if existing is None:
                existing = {
                    "project_id": identifier,
                    "name": resolved.name,
                    "root": str(resolved),
                    "registered_at": datetime.now(timezone.utc).isoformat(),
                }
                projects.append(existing)
            if not data.get("selected_project_id"):
                data["selected_project_id"] = identifier
        return {**existing, "selected": data["selected_project_id"] == identifier}

    def register_chat(self) -> dict[str, object]:
        """The place for conversations that need no folder."""
        root = chat_dir()
        root.mkdir(parents=True, exist_ok=True)
        return self.register(root)

    def unregister(self, project_id: str) -> dict[str, object]:
        with changing_registry(self.path) as data:
            projects = data["projects"]
            remaining = [item for item in projects if item.get("project_id") != project_id]
            if len(remaining) == len(projects):
                raise _not_registered()
            data["projects"] = remaining
            if data.get("selected_project_id") == project_id:
                data["selected_project_id"] = remaining[0]["project_id"] if remaining else None
        return {
            "project_id": project_id,
            "removed_from_registry": True,
            "deleted_files": False,
            "selected_project_id": data.get("selected_project_id"),
        }

    def select(self, project_id: str) -> dict[str, object]:
        with changing_registry(self.path) as data:
            match = next((item for item in data["projects"] if item.get("project_id") == project_id), None)
            if match is None:
                raise _not_registered()
            data["selected_project_id"] = project_id
        return {"selected_project_id": project_id, "root": match.get("root")}

    def get(self, project_id: str) -> dict[str, object]:
        data = load_registry(self.path)
        match = next((item for item in data["projects"] if item.get("project_id") == project_id), None)
        if match is None:
            raise _not_registered()
        return dict(match)

    def open(self, root: Path) -> None:
        """Register the directory a console starts in and select it: that is the project the person means."""
        self.select(str(self.register(root)["project_id"]))


__all__ = ["WorkspaceCatalog", "WorkspaceCatalogError"]
