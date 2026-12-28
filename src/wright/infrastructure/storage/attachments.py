"""Durable, session-scoped image attachments.

The conversation keeps only small attachment references.  Original bytes live
outside the workspace under Wright's state directory, so a resumed session can
rebuild provider requests without putting base64 data in a checkpoint.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO
from uuid import uuid4

from ...common.errors import coded
from ...core.lazy_import import lazy_module
from ...domain.model.attachment import (
    MAX_ATTACHMENTS_PER_TURN,
    AttachmentError,
    AttachmentRecord,
)
from .images import first_frame

# Loaded by the first image.
PIL = lazy_module("PIL")
Image = lazy_module("PIL.Image")
ImageOps = lazy_module("PIL.ImageOps")

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
# Phones take pictures of 50 megapixels.
MAX_IMAGE_PIXELS = 80_000_000
_FORMATS = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
}


def _too_large() -> AttachmentError:
    return coded(AttachmentError("image exceeds 20 MiB limit"), "error.image_too_large", limit="20 MB")


def _too_many_pixels() -> AttachmentError:
    limit = MAX_IMAGE_PIXELS // 1_000_000
    return coded(AttachmentError(f"image exceeds {limit} megapixel limit"), "error.image_pixels", limit=limit)


@contextmanager
def _decoding() -> Iterator[None]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)  # the size is checked here
            yield
    except Image.DecompressionBombError as exc:
        raise _too_many_pixels() from exc
    except PIL.UnidentifiedImageError as exc:
        raise coded(AttachmentError("file is not a valid image"), "error.image_unreadable") from exc
    except (OSError, SyntaxError) as exc:
        raise coded(AttachmentError("image cannot be decoded"), "error.image_unreadable") from exc


def _check_size(image: Any) -> None:
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise _too_many_pixels()


def inspect_image(path: Path | BinaryIO) -> tuple[str, str, int, int]:
    """Validate uploads and tool artifacts with the same format/decode limits."""
    with _decoding():
        with Image.open(path) as image:
            _check_size(image)
            image.verify()
        with Image.open(path) as image:
            image.load()
            if image.format not in _FORMATS:
                raise coded(AttachmentError("only PNG, JPEG, and WebP images are supported"), "error.image_unreadable")
            if getattr(image, "is_animated", False):
                raise AttachmentError("animated images are not supported")
            media_type, suffix = _FORMATS[image.format]
            return media_type, suffix, image.width, image.height


def supported_image(data: bytes) -> bytes:
    """``data`` itself, or a PNG of its first frame when it moves or has a format that models do not read."""
    with _decoding(), Image.open(BytesIO(data)) as image:
        _check_size(image)
        if image.format in _FORMATS and not getattr(image, "is_animated", False):
            return data
        return first_frame(image)


def checked_image(data: bytes) -> bytes:
    """``data`` in a format that models read. Raises AttachmentError when it cannot be attached."""
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise _too_large()
    data = supported_image(data)
    inspect_image(BytesIO(data))
    return data


def image_as(data: bytes, format: str) -> bytes:
    """The picture as PNG, JPEG or WEBP; the same bytes when it already is."""
    with _decoding(), Image.open(BytesIO(data)) as image:
        if image.format == format:
            return data
        converted = image.convert("RGB") if format == "JPEG" else image
        target = BytesIO()
        converted.save(target, format, **({} if format == "PNG" else {"quality": 92}))
        return target.getvalue()


class AttachmentStore:
    """Own image bytes for one project; records remain owned by a session."""

    def __init__(self, root: Path, session_id: str) -> None:
        self.root = root.resolve()
        self.session_id = session_id
        self.session_root = self.root / session_id

    def register_path(
        self, source: Path, records: dict[str, AttachmentRecord]
    ) -> AttachmentRecord:
        source = source.expanduser().resolve()
        if not source.exists():
            raise coded(AttachmentError(f"attachment does not exist: {source}"), "error.path_missing", path=source)
        if not source.is_file():
            raise coded(AttachmentError(f"attachment is not a file: {source}"), "error.path_is_special", path=source)
        if source.stat().st_size > MAX_ATTACHMENT_BYTES:
            raise _too_large()
        with source.open("rb") as handle:
            return self._register_stream(source.name, handle, records)

    def register_bytes(
        self,
        filename: str,
        data: bytes,
        records: dict[str, AttachmentRecord],
    ) -> AttachmentRecord:
        if len(data) > MAX_ATTACHMENT_BYTES:
            raise _too_large()
        return self._register_stream(filename, BytesIO(data), records)

    def _register_stream(
        self,
        filename: str,
        source: BinaryIO,
        records: dict[str, AttachmentRecord],
    ) -> AttachmentRecord:
        data = source.read(MAX_ATTACHMENT_BYTES + 1)
        if len(data) > MAX_ATTACHMENT_BYTES:
            raise _too_large()
        data = supported_image(data)
        media_type, suffix, width, height = inspect_image(BytesIO(data))
        size, checksum = len(data), hashlib.sha256(data).hexdigest()
        self.session_root.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(prefix=".upload-", dir=self.session_root)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            for record in records.values():
                if record.sha256 == checksum and record.size == size:
                    temporary.unlink(missing_ok=True)
                    return record
            attachment_id = f"att_{uuid4().hex}"
            destination = self.session_root / f"{attachment_id}{suffix}"
            os.chmod(temporary, 0o600)
            os.replace(temporary, destination)
            self._write_thumbnail(destination, attachment_id)
            return AttachmentRecord(
                id=attachment_id,
                filename=Path(filename).name or f"image{suffix}",
                media_type=media_type,
                size=size,
                sha256=checksum,
                width=width,
                height=height,
                storage_path=str(destination.relative_to(self.root)),
            )
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

    def _write_thumbnail(self, source: Path, attachment_id: str) -> None:
        """Create a small local preview; the original is never rewritten."""
        target = self.session_root / f"{attachment_id}.thumb.webp"
        try:
            with Image.open(source) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((320, 320))
                if image.mode not in {"RGB", "RGBA"}:
                    image = image.convert("RGB")
                image.save(target, format="WEBP", quality=80, method=4)
            os.chmod(target, 0o600)
        except OSError as exc:
            target.unlink(missing_ok=True)
            raise AttachmentError("image thumbnail could not be created") from exc

    def _record_path(self, record: AttachmentRecord) -> Path:
        path = (self.root / record.storage_path).resolve()
        if self.session_root not in path.parents:
            raise AttachmentError("attachment belongs to another session")
        return path

    def read_bytes(self, record: AttachmentRecord) -> bytes:
        path = self._record_path(record)
        if not path.is_file():
            raise AttachmentError("attachment bytes are unavailable")
        data = path.read_bytes()
        if len(data) != record.size or hashlib.sha256(data).hexdigest() != record.sha256:
            raise AttachmentError("attachment bytes failed integrity check")
        return data

    def path_for(self, record: AttachmentRecord) -> Path:
        path = self._record_path(record)
        if not path.is_file():
            raise AttachmentError("attachment bytes are unavailable")
        return path

    def thumbnail_path_for(self, record: AttachmentRecord) -> Path:
        self._record_path(record)
        path = self.session_root / f"{record.id}.thumb.webp"
        if not path.is_file():
            raise AttachmentError("attachment thumbnail is unavailable")
        return path

    def copy_to(
        self, session_id: str, records: dict[str, AttachmentRecord],
    ) -> dict[str, AttachmentRecord]:
        """Copy these images into another session's folder; returns its records."""
        target = AttachmentStore(self.root, session_id)
        target.session_root.mkdir(parents=True, exist_ok=True)
        copied: dict[str, AttachmentRecord] = {}
        for key, record in records.items():
            source = self._record_path(record)
            destination = target.session_root / source.name
            if source.is_file():
                shutil.copy2(source, destination)
            thumbnail = self.session_root / f"{record.id}.thumb.webp"
            if thumbnail.is_file():
                shutil.copy2(thumbnail, target.session_root / thumbnail.name)
            copied[key] = replace(record, storage_path=str(destination.relative_to(self.root)))
        return copied

    def remove(self, record: AttachmentRecord) -> None:
        try:
            path = self._record_path(record)
        except AttachmentError:
            return
        path.unlink(missing_ok=True)
        (self.session_root / f"{record.id}.thumb.webp").unlink(missing_ok=True)
        if self.session_root.is_dir() and not any(self.session_root.iterdir()):
            self.session_root.rmdir()


class DraftAttachments:
    """Host-local attachment chips that are consumed by the next user turn."""

    def __init__(
        self, store: AttachmentStore, records: dict[str, AttachmentRecord], project: Callable[[], Path] = Path.cwd,
    ) -> None:
        """``project`` is where a relative path starts, wherever Wright itself was started."""
        self.store = store
        self._project = project
        self.records = records
        self.ids: list[str] = []

    def attach_paths(self, paths: list[str]) -> list[AttachmentRecord]:
        if not paths:
            raise coded(AttachmentError("usage: /attach PATH..."), "notice.attach_usage")
        added: list[AttachmentRecord] = []
        for raw_path in paths:
            if len(self.ids) >= MAX_ATTACHMENTS_PER_TURN:
                raise coded(AttachmentError("a turn may include at most 10 images"), "error.image_count", limit=MAX_ATTACHMENTS_PER_TURN)
            record = self.store.register_path(self._project() / Path(raw_path).expanduser(), self.records)
            self.records[record.id] = record
            if record.id not in self.ids:
                self.ids.append(record.id)
                added.append(record)
        return added

    def summaries(self) -> list[AttachmentRecord]:
        return [self.records[item] for item in self.ids if item in self.records]

    def detach(self, value: str) -> list[AttachmentRecord]:
        if value.strip().lower() == "all":
            indexes = list(range(len(self.ids)))
        else:
            try:
                indexes = [int(value) - 1]
            except ValueError as exc:
                raise coded(AttachmentError("usage: /detach INDEX|all"), "notice.detach_usage") from exc
        removed: list[AttachmentRecord] = []
        for index in sorted(set(indexes), reverse=True):
            if not 0 <= index < len(self.ids):
                raise coded(AttachmentError("attachment index is out of range"), "notice.detach_unknown", index=index + 1)
            attachment_id = self.ids.pop(index)
            record = self.records.pop(attachment_id, None)
            if record is not None:
                self.store.remove(record)
                removed.append(record)
        return list(reversed(removed))

    def put_back(self, ids: list[str]) -> list[AttachmentRecord]:
        """Attach images of a message that was taken back to the next one, as far as there is room."""
        added = [item for item in dict.fromkeys(ids) if item in self.records and item not in self.ids]
        added = added[: max(0, MAX_ATTACHMENTS_PER_TURN - len(self.ids))]
        self.ids.extend(added)
        return [self.records[item] for item in added]

    def consume(self) -> list[str]:
        ids = list(self.ids)
        self.ids.clear()
        return ids
