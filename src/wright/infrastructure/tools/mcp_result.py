"""Turn an MCP ``CallToolResult`` into Wright's ``ToolResult``."""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ...domain.model.mcp import redact
from ...domain.model.tool import ArtifactRef, ToolResult
from ..storage.artifacts import ArtifactStore
from ..storage.saved_results import SHOWN_HEAD_CHARS, SHOWN_TAIL_CHARS, SavedResults

SUPPORTED_IMAGE_MEDIA_TYPES = frozenset({
    "image/png", "image/jpeg", "image/webp", "image/gif",
})
# About 15,000 tokens. The newest results of a conversation are never folded,
# so one unlimited answer could leave no room for the next request.
MAX_RESULT_CHARS = 60_000
MAX_ERROR_CHARS = 4_000

# The ending tells the read tool and the user's programs what a file is. Types
# that a computer would run are left out on purpose: they are saved as .bin.
_SUFFIXES = {
    "application/pdf": ".pdf", "application/json": ".json", "application/xml": ".xml", "application/zip": ".zip",
    "application/gzip": ".gz", "application/msword": ".doc", "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "text/csv": ".csv", "text/html": ".html", "text/markdown": ".md",
    "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif", "image/svg+xml": ".svg",
    "image/bmp": ".bmp", "image/tiff": ".tiff", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg", "audio/flac": ".flac", "video/mp4": ".mp4",
}


def _shorten(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    tail = limit // 5
    return (
        f"{text[:limit - tail]}\n[... {len(text) - limit} of {len(text)} characters left out here. "
        f"Ask the tool for a smaller part if you need them ...]\n{text[-tail:]}"
    )


def _position(shown: str) -> tuple[int, int]:
    """Line and column after ``shown``, counted the way the read tool counts them."""
    lines = shown.splitlines(keepends=True)
    if lines[-1].splitlines()[0] != lines[-1]:
        return len(lines) + 1, 1
    return len(lines), len(lines[-1]) + 1


def _fit(text: str, saved: SavedResults | None, *, suffix: str = ".txt") -> tuple[str, str]:
    """``(where the whole text is, what is shown of it)`` for a text that is too long."""
    try:
        if saved is None:
            raise OSError("this run has no temporary folder")
        path, kept = saved.save_text(text, suffix)
    except OSError as exc:
        return "", f"{_shorten(text)}\n[The whole result could not be saved: {exc.strerror or exc}]"
    head, tail = text[:SHOWN_HEAD_CHARS], text[-SHOWN_TAIL_CHARS:]
    line, column = _position(head)
    whole = "It is saved whole" if kept == len(text) else f"It was too large to keep: only the first {kept} characters are saved"
    note = (
        f"[This result has {len(text)} characters. {whole} in:\n{path}\n"
        "Search that file with grep, or read it in parts with read: "
        f"start_line={line} and start_column={column} go on where the beginning below stops. "
        "Without those tools, ask for a smaller part.]"
    )
    left_out = len(text) - len(head) - len(tail)
    return note, f"{note}\n{head}\n[... {left_out} characters left out here ...]\n{tail}"


def _keep_binary(encoded: str, mime: str, saved: SavedResults | None, secrets: Sequence[str]) -> tuple[Path | None, str]:
    """``(file, "")`` or ``(None, why it was not saved)``."""
    if not encoded:
        return None, "it is empty"
    try:
        data = base64.b64decode("".join(encoded.split()), validate=True)
    except ValueError:
        return None, "it is not valid base64"
    if any(secret.encode("utf-8", "replace") in data for secret in secrets):
        return None, "it contains credentials of this server"
    kind = mime.partition(";")[0].strip().lower()
    suffix = _SUFFIXES.get(kind) or (".txt" if kind.startswith("text/") else ".bin")
    return _keep(data, suffix, saved)


def _keep(data: bytes, suffix: str, saved: SavedResults | None) -> tuple[Path | None, str]:
    try:
        if saved is None:
            raise OSError("this run has no temporary folder")
        return saved.save_bytes(data, suffix), ""
    except OSError as exc:
        return None, f"it could not be saved: {exc.strerror or exc}"


def _same(structured: Any, text: str) -> bool:
    """Whether the text already holds the structured content, as the protocol asks servers to do."""
    if isinstance(structured, dict) and list(structured.values()) == [text]:
        return True
    try:
        return json.loads(text) == structured
    except (ValueError, RecursionError):
        return False


def _clean(value: Any, secrets: Sequence[str]) -> str:
    """Text that can be stored and sent on: valid Unicode, without the server's own credentials."""
    return redact(str(value).encode("utf-8", "replace").decode("utf-8"), secrets)


def to_tool_result(
    result: Any, *, artifact_store: ArtifactStore | None = None,
    run_id: str = "", call_id: str = "", secrets: Sequence[str] = (), saved: SavedResults | None = None,
) -> ToolResult:
    """Text blocks are joined in ``data.content``, and only there: the model reads every field. Images become managed artifacts, other binary content becomes a file.

    A text that is too long is saved whole with ``saved``; the result shows its
    beginning and end and says how to read the rest.

    ``isError=True`` is a failure, and it keeps whatever content came with it.
    """
    parts: list[str] = []
    content: list[dict[str, Any]] = []
    artifacts: list[ArtifactRef] = []
    for block in result.content or []:
        block_type = str(getattr(block, "type", "unknown"))
        text = getattr(block, "text", None)
        resource = getattr(block, "resource", None)
        if text is None and block_type == "resource":
            text = getattr(resource, "text", None)
        if text is not None:
            cleaned = _clean(text, secrets)
            parts.append(cleaned)
        elif block_type == "image":
            data = getattr(block, "data", "")
            mime = str(getattr(block, "mimeType", "image/*"))
            if mime not in SUPPORTED_IMAGE_MEDIA_TYPES:
                mime = _clean(mime, secrets)
                path, why = _keep_binary(str(data), mime, saved, secrets)
                content.append({
                    "type": "image", "media_type": mime,
                    "unsupported": "unsupported image media type",
                })
                parts.append(f"[MCP image unavailable: unsupported media type {mime}; {f'saved in {path}' if path else why}]")
            elif artifact_store is None:
                content.append({"type": "image", "media_type": mime, "unavailable": "artifact storage is unavailable"})
                parts.append("[MCP image unavailable: artifact storage is not configured]")
            else:
                try:
                    ref = artifact_store.register_base64(
                        str(data), name="mcp-image", run_id=run_id,
                        call_id=call_id, media_type=mime,
                    )
                except (ValueError, OSError) as exc:
                    content.append({"type": "image", "media_type": mime, "error": str(exc)})
                    parts.append(f"[MCP image unavailable: {exc}]")
                else:
                    artifacts.append(ref)
                    content.append({"type": "image", "artifact_id": ref.id, "media_type": mime})
                    parts.append(f"[MCP image artifact: {ref.id}]")
        elif block_type == "resource_link":
            uri = _clean(getattr(block, "uri", ""), secrets)
            content.append({"type": "resource_link", "uri": uri, "name": _clean(getattr(block, "name", ""), secrets)})
            parts.append(f"[MCP resource reference: {uri}]")
        else:
            # Audio and binary resources: not for the conversation, but a tool may open the file.
            source = resource if resource is not None else block
            encoded = str(getattr(source, "blob", None) or getattr(source, "data", None) or "")
            size = len(encoded) * 3 // 4
            mime = _clean(getattr(source, "mimeType", None) or "unknown type", secrets)
            path, why = _keep_binary(encoded, mime, saved, secrets)
            content.append({"type": block_type, "media_type": mime, "bytes": size})
            parts.append(f"[MCP {block_type} not shown: {mime}, about {size} bytes; {f'saved in {path}' if path else why}]")
    text = "\n".join(parts)
    where = ""
    error = _shorten(text, MAX_ERROR_CHARS)
    if len(text) > MAX_RESULT_CHARS:
        full, (where, text) = text, _fit(text, saved)
    else:
        full = text
    data: dict[str, Any] = {"content": text}
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        encoded = json.dumps(structured, ensure_ascii=False, default=str)
        cleaned = _clean(encoded, secrets)
        if len(cleaned) > MAX_RESULT_CHARS:
            omitted = f"{len(cleaned)} characters"
            if not text:
                where, data["content"] = _fit(cleaned, saved, suffix=".json")
            elif _same(structured, full):
                omitted += "; the text has the same content"
            else:
                path, why = _keep(cleaned.encode("utf-8"), ".json", saved)
                omitted += f"; saved in {path}" if path else f"; {why}"
            data["structured_content_omitted"] = omitted
        elif _same(structured, full):
            pass  # servers repeat it as text for clients that only read text
        elif cleaned == encoded:
            data["structured_content"] = structured
        else:
            try:
                data["structured_content"] = json.loads(cleaned)
            except ValueError:  # a hidden value was a bare number
                data["structured_content"] = cleaned

    if saved is not None and saved.paths:
        # Interfaces and the folded form of this result find the files here.
        data["saved_files"] = [str(path) for path in saved.paths]
    if getattr(result, "isError", False):
        # An MCP error can still carry a useful typed diagnostic or a managed
        # artifact.  Keep those references available to the caller/UI while
        # preserving the failure status; do not turn a partial result into
        # success just because it has content.
        if data["content"] == error:
            del data["content"]
        return ToolResult.fail(
            "\n".join(filter(None, (where, error))) or "MCP tool returned an error", data,
            content=content, artifacts=artifacts,
        )
    return ToolResult.success(data, content=content, artifacts=artifacts)


__all__ = ["MAX_RESULT_CHARS", "to_tool_result"]
