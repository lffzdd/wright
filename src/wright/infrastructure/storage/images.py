"""Image bytes in the shape a model can take: a format every provider reads, and a size none refuses."""

from __future__ import annotations

import base64
import hashlib
import threading
from collections import OrderedDict
from io import BytesIO
from typing import Any

from ...core.lazy_import import lazy_module

# Loaded by the first image.
Image = lazy_module("PIL.Image")
ImageOps = lazy_module("PIL.ImageOps")

# The largest picture a provider looks at whole (Claude's high-resolution
# models). Claude refuses a request with over 20 images when one has a side
# above 3000, and newer GPT models charge for every pixel they are sent.
LONG_SIDE = 2576
# 5 MB in base64, the lowest limit per image among providers.
MAX_SENT_BYTES = 3_750_000
_CACHE_CHARS = 64_000_000
_ORIENTATION = 0x0112


def data_url(data: bytes, media_type: str) -> str:
    """The image as a request carries it. The same bytes always give the same text, as prompt caches need."""
    return _cache.url(data, media_type)


def fitted(data: bytes, media_type: str) -> tuple[bytes, str]:
    """The image upright and within the limits; unchanged when it already is."""
    with Image.open(BytesIO(data)) as image:
        turned = image.getexif().get(_ORIENTATION, 1) != 1
        if max(image.size) <= LONG_SIDE and len(data) <= MAX_SENT_BYTES and not turned:
            return data, media_type
        photo = image.format == "JPEG"
        if photo:
            image.draft("RGB", (LONG_SIDE, LONG_SIDE))  # decodes a large photo at a fraction of its size
        picture = ImageOps.exif_transpose(image) if turned else image.copy()
    if picture.mode not in {"RGB", "RGBA", "L"}:
        picture = picture.convert("RGBA" if picture.has_transparency_data else "RGB")
    picture.thumbnail((LONG_SIDE, LONG_SIDE), Image.Resampling.LANCZOS)
    if not photo:
        png = _saved(picture, "PNG")
        if len(png) <= MAX_SENT_BYTES:
            return png, "image/png"
    picture = _opaque(picture)
    for quality in (90, 75, 50):
        jpeg = _saved(picture, "JPEG", quality=quality)
        if len(jpeg) <= MAX_SENT_BYTES:
            break
    return jpeg, "image/jpeg"


def first_frame(image: Any) -> bytes:
    """An image in another format, or a moving one, as a still PNG."""
    image.seek(0)
    picture = ImageOps.exif_transpose(image)
    if picture.mode not in {"RGB", "RGBA", "L"}:
        picture = picture.convert("RGBA" if picture.has_transparency_data else "RGB")
    return _saved(picture, "PNG")


def _opaque(picture: Any) -> Any:
    if picture.mode != "RGBA":
        return picture
    page = Image.new("RGB", picture.size, "white")
    page.paste(picture, mask=picture.getchannel("A"))
    return page


def _saved(picture: Any, kind: str, **options: Any) -> bytes:
    out = BytesIO()
    picture.save(out, kind, **options)
    return out.getvalue()


class _Cache:
    """Every request carries every image again; fitting one may take half a second."""

    def __init__(self) -> None:
        self._urls: OrderedDict[bytes, str] = OrderedDict()
        self._chars = 0
        self._lock = threading.Lock()

    def url(self, data: bytes, media_type: str) -> str:
        key = hashlib.sha256(data).digest()
        with self._lock:
            found = self._urls.get(key)
            if found is not None:
                self._urls.move_to_end(key)
                return found
        sent, kind = fitted(data, media_type)
        url = f"data:{kind};base64,{base64.b64encode(sent).decode('ascii')}"
        with self._lock:
            if key not in self._urls:
                self._urls[key] = url
                self._chars += len(url)
            while self._chars > _CACHE_CHARS and len(self._urls) > 1:
                self._chars -= len(self._urls.popitem(last=False)[1])
        return url


_cache = _Cache()

__all__ = ["LONG_SIDE", "MAX_SENT_BYTES", "data_url", "first_frame", "fitted"]
