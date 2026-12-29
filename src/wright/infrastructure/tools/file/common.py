"""Shared infrastructure utilities, caching, and access descriptors for file tools."""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from ....core.text_encoding import SAMPLE_BYTES, text_encoding
from ....domain.gateway.runtime_types import FileMetadata
from ....domain.model.tool import AccessTarget, ToolAccess, ToolResult
from ....domain.model.tool_runtime import ToolRuntime
from ...runtime import AuthorizedExecution, ExecutionPath
from .history import seen_content
from .shown import shown_by_command

MAX_READ_CHARS = 1_000_000
MAX_PAGES = 50
FILE_UNCHANGED = "File unchanged since last read."
_EDIT_OCCURRENCE_LIMIT = 5
_EDIT_PREVIEW_RADIUS = 2
_EDIT_PREVIEW_LINE_CHARS = 200
_FILE_VIEWS_KEY = "file_views"
_MAX_FILE_VIEWS = 100
_MAX_FILE_VIEW_CHARS = 8_000_000
# "edit": the content is the whole file as an edit left it, of which the model has not seen every part.
FileViewOrigin = Literal["read", "write", "edit"]

_MAX_ERRORS = 10
_ERROR_CHARS = 400
_path_locks_guard = threading.Lock()
_path_locks: dict[Path, threading.RLock] = {}


def _backend(runtime: ToolRuntime) -> AuthorizedExecution:
    if runtime.execution is None:
        raise RuntimeError("file tool requires an invocation authorization")
    return runtime.execution


def _safe_path(path: str, runtime: ToolRuntime) -> ExecutionPath:
    return _backend(runtime).resolve_path(path)


def _path_lock(path: ExecutionPath) -> threading.RLock:
    with _path_locks_guard:
        return _path_locks.setdefault(Path(path.value), threading.RLock())


def _not_a(
    wanted: Literal["file", "directory", "file or directory"], path: ExecutionPath, now: FileMetadata, runtime: ToolRuntime,
    data: Any = None,
) -> ToolResult:
    """Why a path cannot be used. The model reads it in full, so a wrong starting folder shows."""
    params = {"path": _shown_path(path, runtime)}
    if now.kind == "missing":
        return ToolResult.fail(
            f"Not a {wanted}: {path.value} does not exist.{_did_you_mean(path, runtime)}", data=data,
            code="error.path_missing", params=params,
        )
    kind, code = {
        "directory": ("directory", "error.path_is_folder"), "file": ("file", "error.path_is_file"),
    }.get(now.kind, ("special file", "error.path_is_special"))
    return ToolResult.fail(f"Not a {wanted}: {path.value} is a {kind}.", data=data, code=code, params=params)


def _did_you_mean(path: ExecutionPath, runtime: ToolRuntime) -> str:
    try:
        folder, meant = _backend(runtime).suggest_paths(path)
    except Exception as exc:  # it only helps along
        logging.getLogger(__name__).debug("nothing suggested for a missing path: %s", exc)
        return ""
    said = f" The nearest folder that exists is {folder}." if folder else ""
    return said + (f" Did you mean {' or '.join(meant)}?" if meant else "")


def _shown_path(path: ExecutionPath, runtime: ToolRuntime) -> str:
    """A path as a person reads it: short inside the project, in full elsewhere and for the project itself."""
    name = runtime.path_name(path) if runtime.path_name is not None else "."
    return path.value if name == "." else name


def _relative_file(path: ExecutionPath, runtime: ToolRuntime) -> str:
    return _backend(runtime).display_path(path)


def _detect_encoding(path: ExecutionPath, runtime: ToolRuntime) -> str:
    return text_encoding(_backend(runtime).read_bytes(path, SAMPLE_BYTES))


def _read_text(path: ExecutionPath, runtime: ToolRuntime, *, replace: bool = False) -> tuple[str, str]:
    encoding = _detect_encoding(path, runtime)
    errors = "replace" if replace else "strict"
    return _backend(runtime).read_text(path, encoding=encoding, errors=errors), encoding


def _write_bytes(path: ExecutionPath, data: bytes, runtime: ToolRuntime) -> None:
    journal = getattr(runtime, "file_journal", None)
    absolute = Path(path.value)
    before = _backend(runtime).read_bytes(path) if journal is not None and absolute.is_file() else None
    _backend(runtime).write_bytes(path, data)
    if journal is None:
        return
    try:
        journal.note_bytes(absolute, before=before, call_id=runtime.tool_call_id, tool_name=runtime.tool_name)
    except Exception as exc:
        logging.getLogger(__name__).warning("change_journal_missed_a_file_write reason=%s", exc)


def _write_text(path: ExecutionPath, content: str, encoding: str, runtime: ToolRuntime) -> None:
    try:
        content.encode(encoding)
    except UnicodeEncodeError as exc:
        raise ValueError(
            f"the file is in {encoding}, which has no {exc.object[exc.start]!r}. "
            "Leave that character out, or convert the file to UTF-8 with a command first if that is wanted"
        ) from exc
    journal = getattr(runtime, "file_journal", None)
    before = None
    existed = False
    absolute = Path(path.value)
    if journal is not None and absolute.is_file():
        existed = True
        try:
            before = _backend(runtime).read_text(path, encoding=encoding)
        except (OSError, UnicodeError):
            before = None
    _backend(runtime).write_text(path, content, encoding=encoding)
    if journal is None:
        return
    try:
        journal.note_text(
            absolute,
            before=before,
            after=content,
            existed=existed,
            call_id=getattr(runtime, "tool_call_id", ""),
            tool_name=getattr(runtime, "tool_name", ""),
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("change_journal_missed_a_file_write reason=%s", exc)


def _caused_errors(path: ExecutionPath, before: str | None, after: str, runtime: ToolRuntime) -> dict[str, Any]:
    """What an edit broke, for its result. Empty when nothing did or nobody can tell."""
    if before == after:
        return {}
    try:
        found = _backend(runtime).check_edit(path, before, after, cancelled=runtime.is_cancelled)
        lines = [
            f"{_relative_file(place, runtime)}:{problem.line}:{problem.column} {' '.join(problem.message.split())[:_ERROR_CHARS]}"
            + (f" ({problem.code})" if problem.code else "")
            for place, problem in found[:_MAX_ERRORS]
        ]
    except Exception as exc:  # the edit itself is done
        logging.getLogger(__name__).warning("edit not checked: %s", exc)
        return {}
    more = {"more_new_errors": len(found) - _MAX_ERRORS} if len(found) > _MAX_ERRORS else {}
    return {"new_errors": lines, **more} if lines else {}


@dataclass(frozen=True)
class FileView:
    """Process-local snapshot of a file the model has already seen or written."""

    mtime_ns: int
    size: int
    content: str
    origin: FileViewOrigin
    digest: str
    start_line: int | None = None
    start_column: int | None = None
    end_line: int | None = None
    max_chars: int | None = None
    truncated: bool = False
    last_line: int | None = None
    next_start_line: int | None = None
    next_start_column: int | None = None
    # The calls that showed ``content`` to the model; several when it read on part by part.
    calls: tuple[str, ...] = ()

    @property
    def is_complete(self) -> bool:
        """``content`` is all of the file."""
        if self.origin != "read":
            return True
        return (
            self.start_line == 1
            and (self.start_column or 1) == 1
            and self.end_line is None
            and not self.truncated
        )

    @property
    def seen_whole(self) -> bool:
        return self.is_complete and self.origin != "edit"

    def leads_to(self, digest: str, start_line: int, start_column: int) -> bool:
        """A read from there goes on where this one, which began at the top, ended."""
        if self.origin != "read" or self.digest != digest or self.start_line != 1 or (self.start_column or 1) != 1:
            return False
        if self.next_start_line is not None:
            return (self.next_start_line, self.next_start_column) == (start_line, start_column)
        return self.last_line is not None and (self.last_line + 1, 1) == (start_line, start_column)

    def still_shown(self, runtime: ToolRuntime) -> bool:
        """The model can still see it: no part was folded away or summarized since."""
        return runtime.last_request is None or runtime.last_request.shown_calls.issuperset(self.calls)

    def untouched(self, now: FileMetadata) -> bool:
        """Nobody seems to have written to the file since."""
        return now.modified_ns == self.mtime_ns and now.size == self.size


def result_room(runtime: ToolRuntime, most: int) -> int:
    """The bytes one result may take, at most ``most``, with a quarter kept for line numbers and escapes."""
    tokens = runtime.last_request.result_tokens if runtime.last_request is not None else None
    return most if tokens is None else min(most, tokens * 3)


def _file_views(runtime: ToolRuntime) -> dict[str, FileView]:
    views = runtime.scratch.get(_FILE_VIEWS_KEY)
    if views is None:
        views = {}
        runtime.scratch[_FILE_VIEWS_KEY] = views
    return views


def _remember_file_view(runtime: ToolRuntime, path: ExecutionPath, view: FileView) -> None:
    key = path.value
    with runtime.scratch_lock:
        views = _file_views(runtime)
        views.pop(key, None)
        views[key] = view
        total = sum(len(item.content) for item in views.values())
        while len(views) > _MAX_FILE_VIEWS or (
            total > _MAX_FILE_VIEW_CHARS and len(views) > 1
        ):
            oldest_key, evicted = next(iter(views.items()))
            if oldest_key == key:
                break
            del views[oldest_key]
            total -= len(evicted.content)


def _remembered_file_view(runtime: ToolRuntime, path: ExecutionPath) -> FileView | None:
    with runtime.scratch_lock:
        view = _file_views(runtime).get(path.value)
        if view is None and (view := _view_from_history(runtime, path)) is not None:
            _remember_file_view(runtime, path, view)
        if (view is None or not view.is_complete) and (shown := _view_from_command(runtime, path)) is not None:
            view = shown
            _remember_file_view(runtime, path, view)
        return view


def _view_from_command(runtime: ToolRuntime, path: ExecutionPath) -> FileView | None:
    """The file as a command showed it, when all that is in it now is in what the command printed."""
    shown = shown_by_command(path.value, runtime)
    if shown is None:
        return None
    output, call = shown
    now = _backend(runtime).metadata(path)
    # No character takes more than four bytes.
    if now.kind != "file" or now.size > 4 * len(output):
        return None
    content, _ = _read_text(path, runtime, replace=True)
    if not content.strip() or content not in output:
        return None
    return FileView(
        mtime_ns=now.modified_ns, size=now.size, content=content, origin="write", calls=(call,),
        digest=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )


def _view_from_history(runtime: ToolRuntime, path: ExecutionPath) -> FileView | None:
    """What a process before this one showed the model of the file, for a session that was opened again.

    When the file was written is not known, so it never counts as untouched:
    its content is compared before anything relies on the view.
    """
    if runtime.earlier_file_calls is None:
        return None
    seen = seen_content(runtime.earlier_file_calls(path))
    if seen is None:
        return None
    content, calls = seen
    return FileView(
        mtime_ns=-1, size=-1, content=content, origin="write", calls=calls,
        digest=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )


def _stamp_read_view(
    path: ExecutionPath,
    runtime: ToolRuntime,
    *,
    content: str,
    source_content: str,
    start_line: int,
    start_column: int,
    end_line: int | None,
    max_chars: int,
    truncated: bool,
    last_line: int,
    next_start_line: int | None,
    next_start_column: int | None,
) -> None:
    stat = _backend(runtime).metadata(path)
    digest = hashlib.sha256(source_content.encode("utf-8")).hexdigest()
    calls = (runtime.tool_call_id,)
    before = _remembered_file_view(runtime, path)
    if before is not None and before.leads_to(digest, start_line, start_column):
        # Reading on where the last part ended: together they are one view from the first line.
        content, calls = before.content + content, before.calls + calls
        start_line = start_column = 1
    if not truncated and start_line == 1 and start_column == 1 and content == source_content:
        end_line = None
    _remember_file_view(
        runtime,
        path,
        FileView(
            mtime_ns=stat.modified_ns,
            size=stat.size,
            content=content,
            origin="read",
            digest=digest,
            calls=calls,
            start_line=start_line,
            start_column=start_column,
            end_line=end_line,
            max_chars=max_chars,
            truncated=truncated,
            last_line=last_line,
            next_start_line=next_start_line,
            next_start_column=next_start_column,
        ),
    )


def _stamp_write_view(
    path: ExecutionPath, runtime: ToolRuntime, content: str, *, origin: FileViewOrigin = "write",
) -> None:
    stat = _backend(runtime).metadata(path)
    _remember_file_view(
        runtime,
        path,
        FileView(
            mtime_ns=stat.modified_ns,
            size=stat.size,
            content=content,
            origin=origin,
            digest=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        ),
    )


def _stale(file: str) -> ToolResult:
    return ToolResult.fail(
        "file changed since it was last read; read it again", data={"reason": "stale", "file": file},
        code="error.file_stale", params={"path": file},
    )


def _must_read(view: FileView | None, now: FileMetadata, file: str, *, require_complete: bool = False) -> ToolResult | None:
    """Why the file has to be read before it is changed, as far as that shows without opening it."""
    if view is None:
        return ToolResult.fail(
            "read this path first", data={"reason": "not_read", "file": file},
            code="error.file_not_read", params={"path": file},
        )
    if require_complete and not view.seen_whole:
        return ToolResult.fail(
            "read the whole file before overwriting it", data={"reason": "incomplete", "file": file},
            code="error.file_partly_read", params={"path": file},
        )
    return None if view.is_complete or view.untouched(now) else _stale(file)


def _unread_or_stale(
    path: ExecutionPath,
    runtime: ToolRuntime,
    *,
    require_complete: bool = False,
) -> ToolResult | None:
    relative = _relative_file(path, runtime)
    viewed = _remembered_file_view(runtime, path)
    stat = _backend(runtime).metadata(path)
    blocked = _must_read(viewed, stat, relative, require_complete=require_complete)
    if blocked is not None:
        return blocked
    assert viewed is not None
    current, _ = _read_text(path, runtime, replace=True)
    if hashlib.sha256(current.encode("utf-8")).hexdigest() == viewed.digest:
        return None
    return _stale(relative)


def _numbered_content(content: str, start_line: int) -> str:
    if not content:
        return ""
    parts: list[str] = []
    line_no = start_line
    start = 0
    while start < len(content):
        newline = content.find("\n", start)
        if newline < 0:
            parts.append(f"{line_no}|{content[start:]}")
            break
        parts.append(f"{line_no}|{content[start:newline]}\n")
        line_no += 1
        start = newline + 1
    return "".join(parts)


def _unchanged_read_view(
    viewed: FileView | None,
    *,
    mtime_ns: int,
    size: int,
    start_line: int,
    start_column: int,
    end_line: int | None,
    max_chars: int,
) -> bool:
    return (
        viewed is not None
        and viewed.origin == "read"
        and viewed.mtime_ns == mtime_ns
        and viewed.size == size
        and viewed.start_line == start_line
        and (viewed.start_column or 1) == start_column
        and viewed.end_line == end_line
        and viewed.max_chars == max_chars
    )


def _path_argument(args: dict) -> str:
    for key in ("file", "directory", "path"):
        value = args.get(key)
        if isinstance(value, str) and value:
            return value
    return "."


def _file_access(
    args: dict,
    *,
    operations: frozenset,
    recursive: bool = False,
    reason: str,
) -> ToolAccess:
    key = "directory" if "directory" in args else "path" if "path" in args else "file"
    value = _path_argument(args)
    targets = tuple(
        AccessTarget(key, value, operation, recursive, "directory" if recursive else "file")
        for operation in operations
    )
    flags = tuple(
        flag
        for flag, operation in (("reads_files", "file_read"), ("writes_files", "file_write"))
        if operation in operations
    )
    return ToolAccess(operations, targets, subject=value, risk_flags=flags, reason=reason)


def _describe_file_read(args: dict) -> ToolAccess:
    recursive = "file" not in args
    return _file_access(
        args,
        operations=frozenset({"file_read"}),
        recursive=recursive,
        reason="read files or directory entries",
    )


def _describe_file_write(args: dict) -> ToolAccess:
    return _file_access(
        args,
        operations=frozenset({"file_read", "file_write"}),
        reason="read and write the requested file",
    )


def _describe_file_edit(args: dict) -> ToolAccess:
    return _describe_file_write(args)


def page_range(pages: str | None, count: int, limit: int = MAX_PAGES) -> range:
    if not pages:
        return range(min(count, limit))
    match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", str(pages))
    if match is None:
        raise ValueError('pages must look like "3" or "1-5"')
    first = int(match.group(1))
    last = int(match.group(2) or first)
    if first < 1 or last < first:
        raise ValueError("pages must be a valid 1-based range")
    if last - first + 1 > limit:
        raise ValueError(f"read at most {limit} pages at a time")
    return range(first - 1, min(last, count))
