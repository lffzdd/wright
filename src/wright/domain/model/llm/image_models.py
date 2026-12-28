"""Which way of asking for a picture an endpoint has, and what its models offer."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

ImageDialect = Literal["openai", "google", "dashscope", "siliconflow"]
IMAGE_QUALITIES = ("auto", "low", "medium", "high")
IMAGE_ASPECTS = ("1:1", "3:2", "2:3", "16:9", "9:16")

_GPT_IMAGE = re.compile(r"(?<![a-z])(gpt|chatgpt)-image", re.IGNORECASE)
# Google's small and older image models make one size only.
_GOOGLE_ONE_SIZE = re.compile(r"(2\.5|lite)", re.IGNORECASE)


def image_dialect(base_url: str) -> ImageDialect:
    """OpenAI's format, except where the host is known to have its own."""
    host = (urlsplit(base_url).hostname or "").lower()
    if host == "generativelanguage.googleapis.com":
        return "google"
    if host.endswith(".aliyuncs.com"):
        return "dashscope"
    if host in {"api.siliconflow.cn", "api.siliconflow.com"}:
        return "siliconflow"
    return "openai"


def image_qualities(base_url: str, model: str) -> tuple[str, ...]:
    """The values of ``images.quality`` that change something for this model; empty when none does."""
    dialect = image_dialect(base_url)
    offered = (dialect == "openai" and _GPT_IMAGE.search(model)) or (dialect == "google" and not _GOOGLE_ONE_SIZE.search(model))
    return IMAGE_QUALITIES if offered else ()


__all__ = ["IMAGE_ASPECTS", "IMAGE_QUALITIES", "ImageDialect", "image_dialect", "image_qualities"]
