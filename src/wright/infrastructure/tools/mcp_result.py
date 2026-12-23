"""Turn an MCP ``CallToolResult`` into Wright's ``ToolResult``."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from ...domain.model.mcp import redact
from ...domain.model.tool import ArtifactRef, ToolResult
from ..storage.artifacts import ArtifactStore

SUPPORTED_IMAGE_MEDIA_TYPES = frozenset({
    "image/png", "image/jpeg", "image/webp", "image/gif",
})
# About 15,000 tokens. The newest results of a conversation are never folded,
# so one unlimited answer could leave no room for the next request.
MAX_RESULT_CHARS = 60_000


def _shorten(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    tail = limit // 5
    return (
        f"{text[:limit - tail]}\n[... {len(text) - limit} of {len(text)} characters left out here. "
        f"Ask the tool for a smaller part if you need them ...]\n{text[-tail:]}"
    )


def _clean(value: Any, secrets: Sequence[str]) -> str:
    """Text that can be stored and sent on: valid Unicode, without the server's own credentials."""
    return redact(str(value).encode("utf-8", "replace").decode("utf-8"), secrets)


def to_tool_result(
    result: Any, *, artifact_store: ArtifactStore | None = None,
    run_id: str = "", call_id: str = "", secrets: Sequence[str] = (),
) -> ToolResult:
    """Text blocks are joined, images become managed artifacts, anything else a short description.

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
            content.append({"type": "text", "text": cleaned})
        elif block_type == "image":
            data = getattr(block, "data", "")
            mime = str(getattr(block, "mimeType", "image/*"))
            if mime not in SUPPORTED_IMAGE_MEDIA_TYPES:
                content.append({
                    "type": "image", "media_type": mime,
                    "unsupported": "unsupported image media type",
                })
                parts.append(f"[MCP image unavailable: unsupported media type {mime}]")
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
            # Audio and binary resources: the model cannot read them, so say what they are.
            source = resource if resource is not None else block
            size = len(str(getattr(source, "blob", None) or getattr(source, "data", None) or "")) * 3 // 4
            mime = _clean(getattr(source, "mimeType", None) or "unknown type", secrets)
            content.append({"type": block_type, "media_type": mime, "bytes": size})
            parts.append(f"[MCP {block_type} not shown: {mime}, about {size} bytes]")
    text = "\n".join(parts)
    if len(text) > MAX_RESULT_CHARS:
        text = _shorten(text)
        content = [item for item in content if item["type"] != "text"]
    data: dict[str, Any] = {"content": text}
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        encoded = json.dumps(structured, ensure_ascii=False, default=str)
        cleaned = _clean(encoded, secrets)
        if len(cleaned) > MAX_RESULT_CHARS:
            # Servers repeat structured content as text, so the text usually has it already.
            data["structured_content_omitted"] = f"{len(cleaned)} characters"
            if not text:
                data["content"] = _shorten(cleaned)
        elif cleaned == encoded:
            data["structured_content"] = structured
        else:
            try:
                data["structured_content"] = json.loads(cleaned)
            except ValueError:  # a hidden value was a bare number
                data["structured_content"] = cleaned

    if getattr(result, "isError", False):
        # An MCP error can still carry a useful typed diagnostic or a managed
        # artifact.  Keep those references available to the caller/UI while
        # preserving the failure status; do not turn a partial result into
        # success just because it has content.
        return ToolResult.fail(
            _shorten(text, 4_000) or "MCP tool returned an error", data,
            content=content, artifacts=artifacts,
        )
    return ToolResult.success(data, summary=text[:1_000], content=content, artifacts=artifacts)


__all__ = ["MAX_RESULT_CHARS", "to_tool_result"]
