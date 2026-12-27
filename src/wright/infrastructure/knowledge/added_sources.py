"""What the person added to search, kept outside the project.

``sources.json`` in the folder names paths that are read where they are and web
pages; ``files/`` holds copies of dropped files, ``pages/`` those of web pages.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path, PurePosixPath
from typing import Any

from ...common.errors import coded
from ...core.json_file import changing_json
from ...core.logger import get_logger
from ...core.remove_tree import remove_tree
from ...domain.model.knowledge import KnowledgeError, KnowledgeSource
from .web_page import FetchedPage

logger = get_logger(__name__)

MAX_UPLOAD_BYTES = 30_000_000
# Copies have no path that a person would know, so their names say what they are.
_COPY = "upload:"


class AddedSources:
    def __init__(self, folder: Path) -> None:
        self._list = folder / "sources.json"
        self._files = folder / "files"
        self._pages = folder / "pages"

    def all(self) -> list[KnowledgeSource]:
        data = self._read()
        found = [_path_source(Path(path)) for path in data.get("paths", [])]
        if self._files.is_dir():
            found += [
                KnowledgeSource(path.name, str(path), key=f"{_COPY}{path.name}", id=f"file:{path.name}", kind="file")
                for path in sorted(self._files.iterdir()) if not path.name.startswith(".")
            ]
        for url, page in data.get("pages", {}).items():
            path = self._pages / page["file"]
            ok = path.is_file()
            found.append(KnowledgeSource(
                page.get("title") or url, str(path), ok, "" if ok else "missing", url, f"page:{url}", "page",
                page.get("fetched", 0),
            ))
        return found

    def excluded(self) -> list[str]:
        """Entries of ``knowledge.paths`` that the person took off the list."""
        return list(self._read().get("excluded", []))

    def exclude(self, entry: str) -> None:
        with changing_json(self._list) as data:
            data["excluded"] = [*(item for item in data.get("excluded", []) if item != entry), entry]

    def include(self, entry: str) -> None:
        with changing_json(self._list) as data:
            data["excluded"] = [item for item in data.get("excluded", []) if item != entry]

    def add_path(self, path: Path) -> None:
        with changing_json(self._list) as data:
            if str(path) not in data.setdefault("paths", []):
                data["paths"].append(str(path))

    def add_file(self, name: str, content: bytes) -> None:
        """Keep a copy. ``name`` may name folders; a file of the same name is replaced."""
        parts = PurePosixPath(name.replace("\\", "/")).parts
        if not parts or any(part.startswith(".") or part == "/" or ":" in part for part in parts):
            raise coded(KnowledgeError(f"{name!r} cannot be used as a file name"), "error.knowledge_name", name=name)
        if len(content) > MAX_UPLOAD_BYTES:
            raise coded(KnowledgeError(f"{name} is too large"), "error.knowledge_too_large", name=name)
        target = self._files.joinpath(*parts)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        except OSError as exc:
            raise coded(
                KnowledgeError(f"{name} could not be stored: {exc}"), "error.knowledge_store", name=name,
                reason=exc.strerror or str(exc),
            ) from exc

    def add_page(self, page: FetchedPage) -> None:
        file = hashlib.sha256(page.url.encode()).hexdigest()[:24] + page.suffix
        self._pages.mkdir(parents=True, exist_ok=True)
        (self._pages / file).write_bytes(page.data)
        with changing_json(self._list) as data:
            before = data.setdefault("pages", {}).get(page.url)
            if before and before["file"] != file:
                (self._pages / before["file"]).unlink(missing_ok=True)
            data["pages"][page.url] = {"title": page.title, "file": file, "fetched": time.time()}

    def remove(self, source: KnowledgeSource) -> None:
        """Forget it, with Wright's copy. A path that is read where it is stays there."""
        if source.kind == "file":
            path = Path(source.path)
            if path.is_dir() and not path.is_symlink():
                remove_tree(path)
            else:
                path.unlink(missing_ok=True)
            return
        with changing_json(self._list) as data:
            if source.kind == "page":
                data.get("pages", {}).pop(source.key, None)
                Path(source.path).unlink(missing_ok=True)
            else:
                data["paths"] = [path for path in data.get("paths", []) if f"path:{path}" != source.id]

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self._list.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("the added knowledge sources %s cannot be read: %s", self._list, exc)
            return {}


def _path_source(path: Path) -> KnowledgeSource:
    home = Path.home()
    shown = f"~/{path.relative_to(home).as_posix()}" if path.is_relative_to(home) and path != home else path.as_posix()
    ok = path.exists()
    return KnowledgeSource(shown, str(path), ok, "" if ok else "missing", shown, f"path:{path}")


__all__ = ["MAX_UPLOAD_BYTES", "AddedSources"]
