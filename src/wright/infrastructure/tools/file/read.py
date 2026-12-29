"""read tool implementation."""

from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import PurePath
from typing import Any

from ....core.text_lines import file_lines
from ....domain.model.tool import ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_runtime import ToolRuntime
from ...storage.attachments import (
    MAX_ATTACHMENT_BYTES,
    AttachmentError,
    inspect_image,
    supported_image,
)
from .common import (
    FILE_UNCHANGED,
    MAX_PAGES,
    MAX_READ_CHARS,
    _backend,
    _describe_file_read,
    _detect_encoding,
    _not_a,
    _numbered_content,
    _remember_file_view,
    _remembered_file_view,
    _safe_path,
    _shown_path,
    _stamp_read_view,
    _unchanged_read_view,
    page_range,
    result_room,
)
from .notebook import MAX_IMAGES, Notebook, parse_notebook, show_cell
from .pdf import read_pdf

_IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"II*\0", b"MM\0*")
# Up to here a text file is loaded whole, in several times its size of memory. Of a larger one only the lines asked for are.
MAX_TEXT_BYTES = 100_000_000
# What one read returns when the model sets no max_chars: of a file, and of lines it asked for by number.
DEFAULT_READ_CHARS = 30_000
RANGE_READ_CHARS = 100_000


# As much as Git and ripgrep look at to tell a binary file.
_BINARY_HEAD = 8_000
_UTF16 = (b"\xff\xfe", b"\xfe\xff")
_CUT_TO_FIT = (
    "Cut here so that the results of this reply fit in the context window. "
    "Go on from next_start_line, or search for the lines you need."
)


def _nothing_there(content: str, start_line: int, large: bool) -> str:
    if large:
        return f"The file ends before line {start_line}."
    count = len(file_lines(content))
    return f"The file has only {count:,} {'line' if count == 1 else 'lines'}." if count else "The file is empty."


def _for_model(data: dict[str, Any]) -> dict[str, Any]:
    """Without the fields that say nothing: the lines carry their numbers."""
    return {
        key: value for key, value in data.items()
        if value is not None and value is not False and (key, value) not in {("start_line", 1), ("start_column", 1)}
    }


def _is_image(head: bytes) -> bool:
    return (
        head.startswith(_IMAGE_MAGIC)
        or (head.startswith(b"RIFF") and head[8:12] == b"WEBP")
        or head[4:12] == b"ftypavif"
        or (head.startswith(b"BM") and head[6:10] == bytes(4))
    )


def _read_image(safe_path, runtime: ToolRuntime) -> ToolResult:
    """Register the image so the next model request shows it to the model."""
    capabilities = runtime.capabilities
    artifacts = capabilities.artifacts if capabilities is not None else None
    if artifacts is None:
        return ToolResult.fail("Image viewing is not available in this session", data={"content": ""})
    size = _backend(runtime).metadata(safe_path).size
    if size > MAX_ATTACHMENT_BYTES:
        return ToolResult.fail("Image is larger than 20 MiB", data={"content": ""})
    try:
        data = supported_image(_backend(runtime).read_bytes(safe_path, MAX_ATTACHMENT_BYTES + 1))
        media_type, _suffix, width, height = inspect_image(BytesIO(data))
    except AttachmentError as exc:
        return ToolResult.fail(str(exc), data={"content": ""})
    ref = artifacts.register(
        data,
        name=PurePath(str(safe_path.value)).name or "image",
        media_type=media_type,
        run_id=capabilities.scope.run_id,
        call_id=runtime.tool_call_id,
    )
    return ToolResult.success(
        {"type": "image", "media_type": media_type, "width": width, "height": height, "size": len(data)},
        summary=f"image {width}x{height}",
        artifacts=(ref,),
    )


def _read_notebook(safe_path, runtime: ToolRuntime, notebook: Notebook, pages: str | None, max_chars: int) -> ToolResult:
    """Whole cells with their outputs, as many as fit; at least one, cut short if it has to be."""
    capabilities = runtime.capabilities
    artifacts = capabilities.artifacts if capabilities is not None else None
    count = len(notebook.cells)
    selected = page_range(pages, count, max(count, MAX_PAGES))
    shown: list[str] = []
    kept: list[tuple[bytes, str, str]] = []
    size, truncated = 0, False

    def keep(content: bytes, name: str, media_type: str) -> bool:
        if artifacts is None or len(content) > MAX_ATTACHMENT_BYTES or len(kept) >= MAX_IMAGES:
            return False
        kept.append((content, name, media_type))
        return True

    for index in selected:
        runtime.raise_if_cancelled()
        before = len(kept)
        text = show_cell(notebook.cells[index], index, keep)
        if shown and size + len(text) > max_chars:
            del kept[before:]
            break
        if len(text) > max_chars:
            truncated = True
            text = f"{text[:max_chars]}\n[cell cut short; read it alone with a larger max_chars]"
        shown.append(text)
        size += len(text)
    end = selected.start + len(shown)
    whole = end == count and selected.start == 0 and not truncated
    _stamp_read_view(
        safe_path, runtime, content=notebook.raw, source_content=notebook.raw, start_line=1, start_column=1, end_line=None,
        max_chars=max_chars, truncated=not whole, last_line=0, next_start_line=None, next_start_column=None,
    )
    data: dict[str, Any] = {
        "type": "notebook",
        "content": "\n\n".join(shown),
        "language": notebook.language,
        "cell_count": count,
        "pages": f"{selected.start + 1}-{end}" if shown else "",
        "truncated": truncated or end < selected.stop,
    }
    if end < count:
        data["next_pages"] = f"{end + 1}-{count}"
    # Its schema is not loaded until asked for, so models reach for a script instead.
    data["note"] = "To change cells, use notebook_edit with these ids rather than a script; tool_search gives its parameters."
    refs = tuple(
        artifacts.register(content, name=name, media_type=media_type, run_id=capabilities.scope.run_id, call_id=runtime.tool_call_id)
        for content, name, media_type in kept
    ) if artifacts is not None and capabilities is not None else ()
    return ToolResult.success(data, artifacts=refs)


def read_file(
    file: str,
    start_line: int = 1,
    start_column: int = 1,
    end_line: int | None = None,
    max_chars: int | None = None,
    pages: str | None = None,
    images: bool = False,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        safe_path = _safe_path(file, runtime)

        if (now := _backend(runtime).metadata(safe_path)).kind != "file":
            return _not_a("file", safe_path, now, runtime, data={"content": ""})

        whole_lines = max_chars is None  # a limit the model set is kept to the character
        usual = DEFAULT_READ_CHARS if end_line is None else RANGE_READ_CHARS
        try:
            max_chars = usual if max_chars is None else int(max_chars)
        except (ValueError, TypeError):
            max_chars = usual
        max_chars = max(0, min(max_chars, MAX_READ_CHARS))
        room = result_room(runtime, MAX_READ_CHARS)

        head = _backend(runtime).read_bytes(safe_path, _BINARY_HEAD)
        if _is_image(head):
            return _read_image(safe_path, runtime)
        if head.startswith(b"%PDF-"):
            return read_pdf(safe_path, runtime, pages, min(max_chars, room), bool(images))

        if not head.startswith(_UTF16) and b"\0" in head:
            return ToolResult.fail(
                f"Cannot read binary file: {file} ({now.size:,} bytes). Use a command or a script that knows its format.",
                data={"content": ""}, code="error.file_binary", params={"path": _shown_path(safe_path, runtime)},
            )

        start_line = max(1, int(start_line))
        start_column = max(1, int(start_column))
        if end_line is not None:
            end_line = int(end_line)
            if end_line < start_line:
                return ToolResult.fail("end_line must be greater than or equal to start_line")

        viewed = _remembered_file_view(runtime, safe_path)
        stat = _backend(runtime).metadata(safe_path)
        encoding = _detect_encoding(safe_path, runtime)
        large = stat.size > MAX_TEXT_BYTES
        if large:
            if encoding == "utf-16":
                return ToolResult.fail(
                    f"File is {stat.size / 1_000_000:,.0f} MB of UTF-16 text, which read cannot take in parts. "
                    "Convert it to UTF-8 with a shell command such as iconv and read the copy.",
                    data={"content": ""},
                )
            # No character takes more than four bytes, so this holds one more than can be shown.
            source_content = _backend(runtime).read_line_range(
                safe_path, start_line=start_line, end_line=end_line,
                limit=min(MAX_TEXT_BYTES, 4 * (start_column + max_chars + 1)), cancelled=runtime.is_cancelled,
            ).decode(encoding, errors="replace")
        else:
            source_content = _backend(runtime).read_text(safe_path, encoding=encoding, errors="replace")
        if not large and str(safe_path.value).lower().endswith(".ipynb") and start_line == 1 and end_line is None:
            # Lines asked for by number are those of the file itself.
            notebook = parse_notebook(source_content)
            if notebook is not None:
                return _read_notebook(safe_path, runtime, notebook, pages, min(max_chars, room))
        digest = "" if large else hashlib.sha256(source_content.encode("utf-8")).hexdigest()
        if viewed is not None and viewed.digest == digest and viewed.still_shown(runtime) and _unchanged_read_view(
            viewed,
            mtime_ns=stat.modified_ns,
            size=stat.size,
            start_line=start_line,
            start_column=start_column,
            end_line=end_line,
            max_chars=max_chars,
        ):
            assert viewed is not None
            _remember_file_view(runtime, safe_path, viewed)
            return ToolResult.success({
                "content": FILE_UNCHANGED,
                "unchanged": True,
                "start_line": start_line,
                "start_column": start_column,
                "end_line": viewed.last_line,
                "next_start_line": viewed.next_start_line,
                "next_start_column": viewed.next_start_column,
                "truncated": viewed.truncated,
            })

        # Room is counted in bytes: a character of Chinese takes three times the tokens of an English one.
        size = len(source_content.encode("utf-8", errors="replace"))
        fitting = min(max_chars, room * len(source_content) // size if size else room)
        selected: list[str] = []
        total_chars = 0
        truncated = False
        last_line = start_line - 1
        next_start_line: int | None = None
        next_start_column: int | None = None
        for line_number, line in enumerate(file_lines(source_content), start_line if large else 1):
            runtime.raise_if_cancelled()
            if line_number < start_line:
                continue
            if end_line is not None and line_number > end_line:
                break
            visible_line = line[start_column - 1:] if line_number == start_line else line
            remaining = fitting - total_chars
            if len(visible_line) > remaining and selected and (whole_lines or fitting < max_chars):
                # Wright's own cut: whole lines, so that the next part starts at the beginning of one.
                truncated = True
                next_start_line, next_start_column = line_number, 1
                break
            if len(visible_line) > remaining:
                selected.append(visible_line[:remaining])
                total_chars = fitting
                last_line = line_number
                truncated = True
                consumed_column = (
                    start_column + remaining
                    if line_number == start_line
                    else 1 + remaining
                )
                next_start_line = line_number
                next_start_column = consumed_column
                break
            selected.append(visible_line)
            total_chars += len(visible_line)
            last_line = line_number
        content = "".join(selected)
        if not large:
            _stamp_read_view(
                safe_path,
                runtime,
                content=content,
                source_content=source_content,
                start_line=start_line,
                start_column=start_column,
                end_line=end_line,
                max_chars=max_chars,
                truncated=truncated,
                last_line=last_line,
                next_start_line=next_start_line,
                next_start_column=next_start_column,
            )
        data = {
            "content": _numbered_content(content, start_line),
            "start_line": start_line,
            "start_column": start_column,
            "end_line": last_line,
            "next_start_line": next_start_line,
            "next_start_column": next_start_column,
            "truncated": truncated,
            # An edit keeps it; a script that writes the file has to name it.
            **({"encoding": encoding} if encoding not in {"utf-8", "utf-8-sig"} else {}),
            **({"note": note} if (note := _CUT_TO_FIT if truncated and fitting < max_chars else (
                "" if selected else _nothing_there(source_content, start_line, large))) else {}),
        }
        return ToolResult.success(data, model_data=_for_model(data))
    except Exception as e:
        return ToolResult.fail(str(e), data={"content": ""})


read_file_tool = Tool(
    name="read",
    roles=ALL_ROLES,
    description=(
        "Read a workspace file. Each returned line is prefixed with N| for reference; "
        "do not copy those prefixes into edit. An identical unchanged re-read "
        "returns a short stub. Images are shown to you as images. "
        "PDFs return extracted text per page, and a picture of each page with hardly any text, such as a scan; "
        "use pages (e.g. \"1-5\") for long documents, and images to see charts, layout or text that came out garbled. "
        "Jupyter notebooks return their cells with ids and outputs; pages then means cells."
    ),
    parameters={
        "type": "object",
        "properties": {
            "file": {
                "type": "string",
                "description": "Path relative to the session's current working directory",
            },
            "start_line": {"type": "integer", "minimum": 1, "default": 1},
            "start_column": {"type": "integer", "minimum": 1, "default": 1},
            "end_line": {"type": "integer", "minimum": 1},
            "max_chars": {"type": "integer", "minimum": 0, "maximum": MAX_READ_CHARS,
                          "description": f"{DEFAULT_READ_CHARS} by default, {RANGE_READ_CHARS} with end_line"},
            "pages": {"type": "string", "description": "PDF pages or notebook cells: a 1-based number or range, e.g. \"3\" or \"1-5\""},
            "images": {"type": "boolean", "default": False, "description": "Also show the PDF pages as pictures"},
        },
        "required": ["file"],
    },
    call=lambda args, runtime: read_file(**args, runtime=runtime),
    access_descriptor=_describe_file_read,
    is_concurrency_safe=lambda args: True,
    required_capabilities=frozenset({"execution", "artifacts"}),
)
