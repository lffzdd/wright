"""Images pasted or dropped into a terminal's input line.

The line holds a marker such as ``[Image #1]``, and the message takes the
images whose markers are still in it when it is sent. Only then are they
stored, so an image follows the text into whichever session it is sent to,
and one whose marker was deleted leaves nothing behind.
"""

from __future__ import annotations

import os
import re
import shlex
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ..application.composition.terminal_input import copied_image, image_from_file

_MARKER = re.compile(r"\[Image #(\d+)\]")
_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif"}
# Longer pastes are text, whatever they contain.
_LONGEST_DROP = 10_000
# Images of messages already sent stay, for a message that is recalled and sent again.
_KEPT_BYTES = 100_000_000


class PastedImages:
    def __init__(self) -> None:
        self._images: OrderedDict[int, tuple[str, bytes]] = OrderedDict()
        self._count = 0
        self._lock = threading.Lock()

    def paste(self) -> str:
        """The marker of the image on the clipboard; empty without one. Raises ValueError when it cannot be used."""
        found = copied_image()
        return self.add([found]) if found is not None else ""

    def drop(self, paths: list[Path]) -> str:
        """The markers of image files. Raises ValueError or OSError when one of them cannot be used."""
        return self.add([image_from_file(path) for path in paths])

    def of(self, text: str) -> list[tuple[str, bytes]]:
        """The images whose markers are in ``text``, in the order of the text."""
        numbers = dict.fromkeys(int(number) for number in _MARKER.findall(text))
        with self._lock:
            return [self._images[number] for number in numbers if number in self._images]

    def add(self, found: list[tuple[str, bytes]]) -> str:
        """The markers of these images, by name and content."""
        markers = []
        with self._lock:
            for image in found:
                self._count += 1
                self._images[self._count] = image
                markers.append(f"[Image #{self._count}]")
            while len(self._images) > len(found) and sum(len(data) for _name, data in self._images.values()) > _KEPT_BYTES:
                self._images.popitem(last=False)
        return " ".join(markers)


def dropped_images(text: str) -> list[Path]:
    """The image files that ``text`` names when it is nothing else, as a terminal types them for a dropped file."""
    text = text.strip()
    if not text or len(text) > _LONGEST_DROP:
        return []
    paths = [_path(word) for word in _words(text)]
    if paths and all(path is not None and is_image(path) for path in paths):
        return [path for path in paths if path is not None]
    return []


def _words(text: str) -> list[str]:
    whole = _path(text)
    if whole is not None and is_image(whole):
        return [text]  # some terminals leave the spaces of a name as they are
    if os.name == "nt":
        return [quoted or bare for quoted, bare in re.findall(r'"([^"]+)"|(\S+)', text)]
    try:
        return shlex.split(text)
    except ValueError:
        return []


def _path(word: str) -> Path | None:
    if word.startswith("file://"):
        word = unquote(urlsplit(word).path)
        if os.name == "nt":
            word = word.lstrip("/")
    path = Path(word)
    return path if path.is_absolute() else None


def is_image(path: Path) -> bool:
    try:
        return path.suffix.lower() in _SUFFIXES and path.is_file()
    except (OSError, ValueError):  # not a name a file can have
        return False


__all__ = ["PastedImages", "dropped_images", "is_image"]
