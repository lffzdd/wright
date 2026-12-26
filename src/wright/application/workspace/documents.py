"""Files a person attaches to a message, other than images.

The original is kept outside the edited workspace. The agent works on a copy in
the session's temporary folder, which its file tools and commands can read. The
message names that copy, and carries the text itself when it is short.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...core.logger import get_logger
from ...core.paths import session_dir

logger = get_logger(__name__)
# In base64 it still fits one message between Wright's processes.
MAX_DOCUMENT_BYTES = 40_000_000
MAX_INLINE_CHARS = 20_000
COPIES = "attachments"
_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*\[\]]')


class DocumentError(ValueError):
    pass


def store_document(session: Any, filename: str, data: bytes) -> dict[str, Any]:
    if not data:
        raise coded(DocumentError("document is empty"), "error.document_empty", name=filename)
    if len(data) > MAX_DOCUMENT_BYTES:
        limit = MAX_DOCUMENT_BYTES // 1_000_000
        raise coded(DocumentError(f"document exceeds {limit} MB"), "error.document_too_large", name=filename, limit=limit)
    name = Path(filename).name
    if not name or name in {".", ".."}:
        raise DocumentError("document filename is invalid")
    root = _root(session)
    destination_dir = _folder(root, str(session.session_id))
    destination_dir.mkdir(parents=True, exist_ok=True)
    document_id = f"doc_{uuid4().hex}"
    target = destination_dir / document_id
    _write(target, data)
    return {
        "id": document_id,
        "filename": name,
        "copy": _free_name(session, name),
        "media_type": "text/plain" if _text(data) is not None else "application/octet-stream",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "storage_path": target.relative_to(root).as_posix(),
        "inlined": _text(data) is not None,
    }


def render_documents(session: Any, document_ids: list[str], folder: Path | None = None) -> str:
    """The part of a message that stands for these files. ``folder`` is the session's temporary folder."""
    if not document_ids:
        return ""
    documents = getattr(session, "documents", {}) or {}
    root = _root(session)
    blocks: list[str] = []
    for document_id in document_ids:
        record = documents.get(document_id)
        if not isinstance(record, dict):
            raise DocumentError(f"unknown document: {document_id}")
        data = _read(root, record)
        copy = _place(folder, record, data) if folder is not None else None
        name = _UNSAFE.sub("_", str(record.get("filename")))
        header = f"[attached file {name} size={len(data)}{f' at {copy}' if copy else ''}]"
        text = _text(data)
        if text is None:
            blocks.append(header)
        elif len(text) > MAX_INLINE_CHARS:
            rest = "the rest is in the file" if copy else "cut short"
            blocks.append(f"{header}\n{text[:MAX_INLINE_CHARS]}\n…({len(text)} characters in all; {rest})")
        else:
            blocks.append(f"{header}\n{text}")
    return "\n\n".join(blocks)


def restore_copies(session: Any, folder: Path | None) -> None:
    """Put back copies that earlier messages name: the folder is cleared after a week, and a fork starts empty."""
    if folder is None:
        return
    for record in (getattr(session, "documents", {}) or {}).values():
        if (folder / COPIES / _copy_name(record)).exists():
            continue
        try:
            _place(folder, record, _read(_root(session), record))
        except (DocumentError, OSError) as exc:
            logger.warning("Attached file %s could not be put back: %s", record.get("filename"), exc)


def copy_documents(
    project_root: Path, target_id: str, documents: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Give a forked session its own originals; returns its records."""
    root = session_dir(project_root)
    target = _folder(root, target_id)
    copied = {}
    for key, record in documents.items():
        source = root / str(record.get("storage_path") or "")
        destination = target / source.name
        if source.is_file():
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        copied[key] = {**record, "storage_path": destination.relative_to(root).as_posix()}
    return copied


def delete_documents(project_root: Path, session_id: str) -> None:
    shutil.rmtree(_folder(session_dir(project_root), session_id), ignore_errors=True)


def _root(session: Any) -> Path:
    return session_dir(Path(getattr(session, "project_root", None) or session.workspace_dir))


def _folder(root: Path, session_id: str) -> Path:
    return root / "documents" / session_id


def _copy_name(record: dict[str, Any]) -> str:
    return str(record.get("copy") or _UNSAFE.sub("_", str(record.get("filename") or "file")))


def _free_name(session: Any, filename: str) -> str:
    """A name no other attached file of the session has, also where case does not count."""
    path = Path(_UNSAFE.sub("_", filename))
    stem, suffix = path.stem[:100], path.suffix[:20]
    taken = {_copy_name(record).lower() for record in (getattr(session, "documents", {}) or {}).values()}
    name, number = f"{stem}{suffix}", 1
    while name.lower() in taken:
        number += 1
        name = f"{stem}-{number}{suffix}"
    return name


def _read(root: Path, record: dict[str, Any]) -> bytes:
    path = (root / str(record.get("storage_path") or "")).resolve()
    if root.resolve() not in path.parents:
        raise DocumentError("document path escapes the session store")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise DocumentError(f"attached file {record.get('filename')} is gone") from exc
    if hashlib.sha256(data).hexdigest() != record.get("sha256"):
        raise DocumentError("document bytes failed an integrity check")
    return data


def _place(folder: Path, record: dict[str, Any], data: bytes) -> Path | None:
    """The agent's copy, written when it is not there; None when it cannot be written."""
    copies = folder / COPIES
    target = copies / _copy_name(record)
    try:
        copies.mkdir(mode=0o700, exist_ok=True)
        # Commands may write here, so a link could lead anywhere.
        if copies.is_symlink():
            raise OSError(f"{copies} is a link")
        if not target.exists():
            _write(target, data)
    except OSError as exc:
        logger.warning("Attached file %s has no copy to work on: %s", record.get("filename"), exc)
        return None
    return target


def _write(target: Path, data: bytes) -> None:
    descriptor, name = tempfile.mkstemp(prefix=".wright-", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        os.replace(name, target)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _text(data: bytes) -> str | None:
    if b"\0" in data[:8192] or data.startswith(b"%PDF-"):
        return None
    try:
        return data.decode("utf-8")
    except UnicodeError:
        return None


__all__ = ["DocumentError", "copy_documents", "delete_documents", "render_documents", "restore_copies", "store_document"]
