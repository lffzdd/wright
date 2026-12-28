"""Asking a provider for a picture: one request shape and one reply shape for each kind of endpoint."""

from __future__ import annotations

import base64
import binascii
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ...common.errors import coded
from ...core.lazy_import import lazy_module
from ...domain.model.llm.image_models import image_dialect, image_qualities
from ..runtime.network import ensure_public_destination

# Loaded by the first request sent from here.
httpx = lazy_module("httpx")

# High quality at a large size takes OpenAI about two minutes.
REQUEST_TIMEOUT = 300.0
_DOWNLOAD_TIMEOUT = 60.0
_GOOGLE_REVISION = "2026-05-20"
_GOOGLE_SIZES = {"low": "1K", "medium": "2K", "high": "4K"}
# OpenAI's first image models know three sizes; the ones since version 2 take any multiple of 16.
_OPENAI_FIRST = {"1:1": "1024x1024", "3:2": "1536x1024", "2:3": "1024x1536", "16:9": "1536x1024", "9:16": "1024x1536"}
_OPENAI_ANY = {**_OPENAI_FIRST, "16:9": "1536x864", "9:16": "864x1536"}
_OPENAI_SINCE_2 = re.compile(r"gpt-image-(?:[2-9]|\d\d)", re.IGNORECASE)
_DASHSCOPE_SIZES = {"1:1": "1328*1328", "3:2": "1584*1056", "2:3": "1056*1584", "16:9": "1664*928", "9:16": "928*1664"}
_QWEN_SIZES = {name: size.replace("*", "x") for name, size in _DASHSCOPE_SIZES.items()}
_SILICONFLOW_SIZES = {"1:1": "1024x1024", "3:2": "1152x768", "2:3": "768x1152", "16:9": "1280x720", "9:16": "720x1280"}
_MAX_REASON = 300
_SIZE = re.compile(r"(\d{3,4})[x*](\d{3,4})")
# 3:4 still does for 2:3; a square does not.
_NEAR = 0.15


class ImageError(RuntimeError):
    """The provider made no picture; the message says why."""


@dataclass(frozen=True)
class ImageModel:
    """The model that makes the pictures, and how to reach it."""

    ref: str
    provider: str
    provider_name: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    quality: str = "auto"

    @property
    def dialect(self) -> str:
        return image_dialect(self.base_url)

    def url(self, editing: bool) -> str:
        parts = urlsplit(self.base_url)
        paths = {
            "google": "/v1beta/interactions",
            "dashscope": "/api/v1/services/aigc/multimodal-generation/generation",
        }
        path = paths.get(self.dialect)
        if path is None:
            action = "edits" if editing and self.dialect == "openai" else "generations"
            path = f"{parts.path.rstrip('/')}/images/{action}"
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    def headers(self) -> dict[str, str]:
        if self.dialect == "google":
            return {"x-goog-api-key": self.api_key, "Api-Revision": _GOOGLE_REVISION}
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}


@dataclass(frozen=True)
class ImageReply:
    data: bytes = b""
    link: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


def image_request(model: ImageModel, prompt: str, images: Sequence[tuple[bytes, str]] = (), aspect: str = "") -> dict[str, Any]:
    """What to send, as the arguments of an HTTP request. ``images`` are (bytes, media type), to be changed or combined."""
    build = {"google": _google, "dashscope": _dashscope, "siliconflow": _siliconflow}.get(model.dialect, _openai)
    return build(model, prompt, images, aspect)


def _quality(model: ImageModel) -> str:
    return model.quality if model.quality != "auto" and model.quality in image_qualities(model.base_url, model.model) else ""


def _openai(model: ImageModel, prompt: str, images: Sequence[tuple[bytes, str]], aspect: str) -> dict[str, Any]:
    body: dict[str, Any] = {"model": model.model, "prompt": prompt}
    if aspect:
        body["size"] = (_OPENAI_ANY if _OPENAI_SINCE_2.search(model.model) else _OPENAI_FIRST)[aspect]
    if quality := _quality(model):
        body["quality"] = quality
    if not images:
        return {"json": body}
    if urlsplit(model.base_url).hostname == "api.openai.com":
        return {"json": {**body, "images": [{"image_url": _data_url(*image)} for image in images]}}
    # Servers that copy OpenAI's format know the older form with files.
    name = "image" if len(images) == 1 else "image[]"
    files = [(name, (f"image-{number}.{kind.split('/')[-1]}", data, kind)) for number, (data, kind) in enumerate(images, 1)]
    return {"data": body, "files": files}


def _siliconflow(model: ImageModel, prompt: str, images: Sequence[tuple[bytes, str]], aspect: str) -> dict[str, Any]:
    body: dict[str, Any] = {"model": model.model, "prompt": prompt, "batch_size": 1}
    edits_only = "image-edit" in model.model.lower()
    if not edits_only and (aspect or not images):
        sizes = _QWEN_SIZES if "qwen-image" in model.model.lower() else _SILICONFLOW_SIZES
        body["image_size"] = sizes[aspect or "1:1"]
    for number, image in enumerate(images, 1):
        body["image" if number == 1 else f"image{number}"] = _data_url(*image)
    return {"json": body}


def _google(model: ImageModel, prompt: str, images: Sequence[tuple[bytes, str]], aspect: str) -> dict[str, Any]:
    wanted: dict[str, Any] = {"type": "image"}
    if aspect:
        wanted["aspect_ratio"] = aspect
    if quality := _quality(model):
        wanted["image_size"] = _GOOGLE_SIZES[quality]
    parts = [{"type": "image", "mime_type": kind, "data": base64.b64encode(data).decode()} for data, kind in images]
    return {"json": {"model": model.model, "input": [{"type": "text", "text": prompt}, *parts], "response_format": wanted}}


def _dashscope(model: ImageModel, prompt: str, images: Sequence[tuple[bytes, str]], aspect: str) -> dict[str, Any]:
    parameters: dict[str, Any] = {"n": 1, "watermark": False}
    if aspect or not images:
        parameters["size"] = _DASHSCOPE_SIZES[aspect or "1:1"]
    content = [*({"image": _data_url(*image)} for image in images), {"text": prompt}]
    return {"json": {"model": model.model, "input": {"messages": [{"role": "user", "content": content}]}, "parameters": parameters}}


def _data_url(data: bytes, media_type: str) -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode()}"


def image_reply(model: ImageModel, response: Any) -> ImageReply:
    """The picture in a response, or a link to it. Raises ImageError with the provider's own words."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.status_code >= 400:
        reason = _reason(body) or f"HTTP {response.status_code}"
        raise coded(
            ImageError(f"{model.provider_name} made no image (HTTP {response.status_code}): {reason}"),
            "error.image_refused", provider=model.provider_name, reason=reason,
        )
    found = _find(model.dialect, body)
    usage = body.get("usage") if isinstance(body, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    if found is None:
        reason = _reason(body) or "the reply holds no image"
        raise coded(
            ImageError(f"{model.provider_name} made no image: {reason}"),
            "error.image_refused", provider=model.provider_name, reason=reason,
        )
    data, link = found
    return ImageReply(
        data, link, _count(usage, "input_tokens", "total_input_tokens"), _count(usage, "output_tokens", "total_output_tokens"),
    )


def resized_request(sent: dict[str, Any], response: Any, aspect: str, model: ImageModel) -> dict[str, Any] | None:
    """The request with a size the model has, when the provider refused the size and named those it takes.

    Which sizes a model takes differs from one to the next, and no list tells. A refused request makes
    no image and costs nothing. Raises ImageError when no size comes near the wanted shape.
    """
    body = sent.get("json") or sent.get("data") or {}
    name = next((name for name in ("size", "image_size") if name in body), "")
    if response.status_code != 400 or not name:
        return None
    offered = [size for size in dict.fromkeys(_SIZE.findall(response.text)) if "x".join(size) != body[name]]
    if not offered:
        return None
    width, height = map(int, (aspect or "1:1").split(":"))
    ratios = {size: int(size[0]) / int(size[1]) for size in offered}
    nearest = min(offered, key=lambda size: abs(math.log(ratios[size] * height / width)))
    if abs(math.log(ratios[nearest] * height / width)) > _NEAR:
        reason = f"{model.model} makes no {aspect} images, only {', '.join('x'.join(size) for size in offered)}"
        raise coded(ImageError(reason), "error.image_refused", provider=model.provider_name, reason=reason)
    return {key: {**body, name: "x".join(nearest)} if value is body else value for key, value in sent.items()}


def _find(dialect: str, body: Any) -> tuple[bytes, str] | None:
    if not isinstance(body, dict):
        return None
    if dialect == "google":
        blocks = [block for step in _list(body.get("steps")) for block in _list(_get(step, "content"))]
        last = body.get("output_image")
        candidates = [_get(block, "data") for block in (last, *reversed(blocks)) if last is block or _get(block, "type") == "image"]
        return next(((data, "") for data in map(_decoded, candidates) if data), None)
    if dialect == "dashscope":
        choices = _list(_get(body.get("output"), "choices"))
        parts = [part for choice in choices for part in _list(_get(_get(choice, "message"), "content"))]
        link = next((part["image"] for part in parts if isinstance(_get(part, "image"), str)), "")
        return (b"", link) if link else None
    for item in (*_list(body.get("data")), *_list(body.get("images"))):
        if data := _decoded(_get(item, "b64_json")):
            return data, ""
        if isinstance(link := _get(item, "url"), str) and link:
            return (_decoded(link.partition(",")[2]), "") if link.startswith("data:") else (b"", link)
    return None


def _get(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, dict) else None


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _decoded(value: Any) -> bytes:
    if not isinstance(value, str) or not value:
        return b""
    try:
        return base64.b64decode(value)
    except (binascii.Error, ValueError):
        return b""


def _count(usage: dict[str, Any], *names: str) -> int:
    return next((value for name in names if isinstance(value := usage.get(name), int) and not isinstance(value, bool)), 0)


def _reason(body: Any) -> str:
    error = _get(body, "error")
    for value in (_get(error, "message"), error, _get(body, "message")):
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:_MAX_REASON]
    return ""


def download_image(link: str, model: ImageModel, limit: int) -> bytes:
    """The picture a reply links to. The key is not sent along, and nothing but a public HTTPS address is asked.

    A server of the person's own may link to itself.
    """
    parts, own = urlsplit(link), urlsplit(model.base_url)
    if (parts.scheme, parts.netloc) != (own.scheme, own.netloc):
        if parts.scheme != "https" or not parts.hostname:
            raise ImageError(f"{model.provider_name} answered with a link that is not HTTPS")
        ensure_public_destination(parts.hostname, parts.port or 443)
    data = bytearray()
    try:
        with httpx.stream("GET", link, timeout=_DOWNLOAD_TIMEOUT, follow_redirects=False) as response:
            if response.status_code != 200:
                raise ImageError(f"The image could not be downloaded: HTTP {response.status_code}")
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > limit:
                    raise ImageError(f"The image is larger than {limit // (1024 * 1024)} MiB")
    except httpx.HTTPError as exc:
        raise ImageError(f"The image could not be downloaded: {exc}") from exc
    return bytes(data)


__all__ = ["REQUEST_TIMEOUT", "ImageError", "ImageModel", "ImageReply", "download_image", "image_reply", "image_request",
           "resized_request"]
