"""Read what an ACP client sends: prompt blocks, MCP servers and answers.

Everything here is untrusted input. A malformed value becomes an
``INVALID_PARAMS`` error, or a refusal where the client was answering a question.
"""

from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from ...domain.model.session.user_text import ATTACHED_CONTENT_HEADER
from ..i18n import t
from .connection import INVALID_PARAMS, RpcError
from .updates import clip, fenced

MAX_CONTEXT = 100_000
_IMAGE_SUFFIXES = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}

Json = dict[str, Any]


def invalid(message: str) -> RpcError:
    return RpcError(INVALID_PARAMS, message)


def text_field(params: Json, name: str) -> str:
    value = params.get(name)
    if not isinstance(value, str) or not value:
        raise invalid(f"{name} must be a non-empty string")
    return value


def directory_field(params: Json, name: str) -> Path:
    path = Path(text_field(params, name))
    if not path.is_absolute():
        raise invalid(f"{name} must be an absolute path")
    if not path.is_dir():
        raise invalid(f"{name} is not a directory: {path}")
    return path.resolve()


def read_prompt(params: Json, root: Path) -> tuple[str, list[tuple[str, bytes]]]:
    """The prompt text and the images of a ``session/prompt`` request."""
    blocks = params.get("prompt")
    if not isinstance(blocks, list):
        raise invalid("prompt must be a list of content blocks")
    text: list[str] = []
    attached: list[str] = []
    images: list[tuple[str, bytes]] = []
    for block in blocks:
        kind = block.get("type") if isinstance(block, dict) else None
        if kind == "text":
            text.append(_string(block, "text"))
        elif kind == "resource_link":
            text.append(_mention(_string(block, "uri"), root))
        elif kind == "resource":
            resource = block.get("resource")
            if not isinstance(resource, dict) or not isinstance(resource.get("text"), str):
                raise invalid("only text resources can be embedded")
            mention = _mention(_string(resource, "uri"), root)
            text.append(mention)
            attached.append(f"{mention}\n{fenced(clip(resource['text'], MAX_CONTEXT))}")
        elif kind == "image":
            images.append(_image(block, len(images) + 1))
        else:
            raise invalid(f"unsupported prompt content: {kind!r}")
    prompt = "".join(text).strip()
    if attached:
        # Wright captures files named as @[path]. Only the person's own text may ask for that.
        content = "\n\n".join(attached).replace("@[", "@ [")
        prompt = f"{prompt}\n\n{ATTACHED_CONTENT_HEADER}\n{t('acp.context')}\n\n{content}"
    if not prompt and not images:
        raise invalid("prompt is empty")
    return prompt, images


def _string(block: Json, name: str) -> str:
    value = block.get(name)
    if not isinstance(value, str):
        raise invalid(f"{name} must be a string")
    return value


def _mention(uri: str, root: Path) -> str:
    """A file inside the project as ``@path``; anything else as the address itself."""
    parts = urlsplit(uri)
    if parts.scheme != "file":
        return uri
    path = url2pathname(unquote(parts.path) if os.name == "nt" else parts.path)
    try:
        path = Path(path).resolve().relative_to(root).as_posix()
    except (OSError, ValueError):
        pass
    return f"@{path}" + (f"#{parts.fragment}" if parts.fragment else "")


def _image(block: Json, number: int) -> tuple[str, bytes]:
    suffix = _IMAGE_SUFFIXES.get(str(block.get("mimeType")))
    if suffix is None:
        raise invalid(f"unsupported image type: {block.get('mimeType')!r}")
    try:
        return f"image-{number}{suffix}", base64.b64decode(_string(block, "data"), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise invalid("image data is not base64") from exc


def read_mcp_servers(params: Json) -> dict[str, Json]:
    """The client's servers in the form ``mcp.json`` uses. Values are never echoed: they may be secrets."""
    servers = params.get("mcpServers")
    if servers is None:
        return {}
    if not isinstance(servers, list):
        raise invalid("mcpServers must be a list")
    result: dict[str, Json] = {}
    for server in servers:
        if not isinstance(server, dict):
            raise invalid("each MCP server must be an object")
        name, kind = text_field(server, "name"), server.get("type", "stdio")
        if kind == "stdio":
            arguments = server.get("args") or []
            if not isinstance(arguments, list) or not all(isinstance(item, str) for item in arguments):
                raise invalid(f"args of MCP server {name} must be a list of strings")
            result[name] = {
                "type": "stdio", "command": text_field(server, "command"),
                "args": arguments, "env": _pairs(server.get("env"), name) or None,
            }
        elif kind in {"http", "sse"}:
            result[name] = {
                "type": kind, "url": text_field(server, "url"),
                "headers": _pairs(server.get("headers"), name) or None,
            }
        else:
            raise invalid(f"unsupported transport of MCP server {name}")
    return result


def _pairs(items: Any, server: str) -> dict[str, str]:
    pairs = {}
    if not isinstance(items, (list, type(None))):
        raise invalid(f"env and headers of MCP server {server} must be lists")
    for item in items or ():
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("value"), str):
            raise invalid(f"env and headers of MCP server {server} need a name and a value")
        pairs[item["name"]] = item["value"]
    return pairs


def chosen_option(result: Any, error: Any, offered: list[str]) -> str:
    """The permission answer. Anything but one of the offered options is a refusal."""
    outcome = result.get("outcome") if error is None and isinstance(result, dict) else None
    if isinstance(outcome, dict) and outcome.get("outcome") == "selected":
        option = outcome.get("optionId")
        if isinstance(option, str) and option in offered:
            return option
    return "deny"


def question_form(options: list[str]) -> Json:
    if not options:
        return {
            "type": "object", "required": ["answer"],
            "properties": {"answer": {"type": "string", "title": t("acp.question.answer")}},
        }
    return {
        "type": "object",
        "properties": {
            "choice": {"type": "string", "title": t("acp.question.choice"), "enum": options},
            "answer": {"type": "string", "title": t("acp.question.other")},
        },
    }


def form_answer(result: Any, error: Any) -> str | None:
    """The text typed or chosen in a form, or None when there is no answer."""
    if error is not None or not isinstance(result, dict) or result.get("action") != "accept":
        return None
    content = result.get("content")
    if not isinstance(content, dict):
        return None
    for name in ("answer", "choice"):
        value = content.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


__all__ = [
    "chosen_option",
    "directory_field",
    "form_answer",
    "invalid",
    "question_form",
    "read_mcp_servers",
    "read_prompt",
    "text_field",
]
