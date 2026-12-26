"""PDF pages for the read tool: their text, and a picture where text does not say enough."""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from io import BytesIO
from pathlib import Path, PurePath
from typing import Any

from ....core.lazy_import import lazy_module
from ....core.logger import get_logger
from ....domain.model.tool import ToolResult
from ....domain.model.tool_runtime import ToolRuntime
from ...runtime.sandbox_profile import clean_environment
from .common import _backend, page_range
from .notebook import MAX_IMAGES

# Loaded by the first PDF.
pypdf = lazy_module("pypdf")
pypdf_errors = lazy_module("pypdf.errors")

logger = get_logger(__name__)
MAX_PDF_BYTES = 100_000_000
# A page with fewer letters and digits is a scan or a drawing, perhaps with a page number.
FEW_CHARACTERS = 20
RENDER_SECONDS = 60.0
POLL_SECONDS = 0.2


def render_pages(data: bytes, pages: Sequence[int], check: Callable[[], None]) -> dict[int, bytes]:
    """JPEG pictures by page index; a page that cannot be drawn is left out. ``check`` may raise to stop."""
    # A file and not a pipe: a communicate() that timed out does not send the rest of its input when called again.
    with tempfile.TemporaryFile() as source:
        source.write(data)
        source.seek(0)
        process = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).with_name("pdf_worker.py")), *map(str, pages)],
            stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_environment(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    deadline = time.monotonic() + RENDER_SECONDS
    try:
        while True:
            try:
                output, _ = process.communicate(timeout=POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                check()
                if time.monotonic() > deadline:
                    logger.warning("Drawing PDF pages took longer than %.0f seconds", RENDER_SECONDS)
                    process.kill()
                    output, _ = process.communicate()
                    break
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    drawn = {}
    for line in output.splitlines():
        try:
            answer = json.loads(line)
        except ValueError:  # cut off by a crash or the time limit
            break
        if "jpeg" in answer:
            drawn[int(answer["page"])] = base64.b64decode(answer["jpeg"])
        else:
            logger.warning("PDF page %d could not be drawn: %s", answer["page"] + 1, answer.get("error"))
    return drawn


def _page_text(page: Any) -> str:
    try:
        return (page.extract_text() or "").strip()
    except Exception as exc:  # a damaged page can fail in many ways; its picture may still work
        logger.warning("PDF page text could not be read: %s", exc)
        return ""


def read_pdf(safe_path, runtime: ToolRuntime, pages: str | None, max_chars: int, images: bool) -> ToolResult:
    """Whole pages, as many as fit; at least one, cut short if it has to be."""
    size = _backend(runtime).metadata(safe_path).size
    if size > MAX_PDF_BYTES:
        return ToolResult.fail(f"PDF is larger than {MAX_PDF_BYTES // 1_000_000} MB", data={"content": ""})
    content = _backend(runtime).read_bytes(safe_path, MAX_PDF_BYTES + 1)
    try:
        reader = pypdf.PdfReader(BytesIO(content))
        # Many files only restrict printing or copying: they open with an empty password.
        if reader.is_encrypted and not reader.decrypt(""):
            return ToolResult.fail("PDF needs a password to open", data={"content": ""}, code="error.pdf_password")
        count = len(reader.pages)
        selected = page_range(pages, count)
        shown: list[str] = []
        pictured: list[int] = []
        used, truncated = 0, False
        for index in selected:
            runtime.raise_if_cancelled()
            body = _page_text(reader.pages[index])
            picture = images or sum(map(str.isalnum, body)) < FEW_CHARACTERS
            text = f"--- page {index + 1} ---\n{body}"
            if shown and (used + len(text) > max_chars or (picture and len(pictured) >= MAX_IMAGES)):
                break
            if len(text) > max_chars:
                truncated = True
                text = f"{text[:max_chars]}\n[page cut short; read it alone with a larger max_chars]"
            if picture:
                pictured.append(index)
            shown.append(text)
            used += len(text)
    except pypdf_errors.PyPdfError as exc:
        return ToolResult.fail(f"PDF cannot be read: {exc}", data={"content": ""})

    end = selected.start + len(shown)
    data: dict[str, Any] = {
        "type": "pdf",
        "content": "\n\n".join(shown),
        "page_count": count,
        "pages": f"{selected.start + 1}-{end}" if shown else "",
        "truncated": truncated or end < selected.stop,
    }
    if end < count:
        last = selected.stop if end < selected.stop else min(end + len(selected), count)
        data["next_pages"] = f"{end + 1}-{last}"
    capabilities = runtime.capabilities
    artifacts = capabilities.artifacts if capabilities is not None else None
    if not pictured or artifacts is None or capabilities is None:
        return ToolResult.success(data)
    drawn = render_pages(content, pictured, runtime.raise_if_cancelled)
    stem = PurePath(str(safe_path.value)).stem or "document"
    refs = tuple(
        artifacts.register(
            drawn[index], name=f"{stem}-page-{index + 1}.jpg", media_type="image/jpeg",
            run_id=capabilities.scope.run_id, call_id=runtime.tool_call_id,
        )
        for index in pictured if index in drawn
    )
    if drawn:
        data["pages_shown_as_images"] = [index + 1 for index in pictured if index in drawn]
    if missing := [index + 1 for index in pictured if index not in drawn]:
        data["pages_without_image"] = missing
    return ToolResult.success(data, artifacts=refs)


__all__ = ["MAX_PDF_BYTES", "read_pdf", "render_pages"]
