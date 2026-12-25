"""What the terminals need around their input line."""

from __future__ import annotations

from pathlib import Path

from ...core.paths import prompt_history_path
from ...domain.gateway.prompt_history import PromptHistory
from ...infrastructure.persistence.prompt_history import PromptHistoryFile
from ...infrastructure.runtime import clipboard
from ...infrastructure.runtime.clipboard import copy_text
from ...infrastructure.runtime.editor import edit_text
from ...infrastructure.storage.attachments import MAX_ATTACHMENT_BYTES, checked_image

__all__ = ["copied_image", "copy_text", "edit_text", "image_from_file", "prompt_history"]


def copied_image() -> tuple[str, bytes] | None:
    """Name and content of the image on the clipboard. Raises AttachmentError when it cannot be attached."""
    found = clipboard.copied_image()
    if found is None:
        return None
    return image_from_file(found) if isinstance(found, Path) else ("image.png", checked_image(found))


def image_from_file(path: Path) -> tuple[str, bytes]:
    """Name and content of an image file. Raises AttachmentError when it cannot be attached."""
    with path.open("rb") as handle:
        return path.name, checked_image(handle.read(MAX_ATTACHMENT_BYTES + 1))


def prompt_history(project_root: Path) -> PromptHistory:
    return PromptHistoryFile(prompt_history_path(project_root))
