"""Jupyter notebooks as cells: parsing, showing and saving them without needless changes."""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from io import BytesIO
from typing import Any

from ...storage.attachments import AttachmentError, inspect_image

Cell = dict[str, Any]
MAX_OUTPUT_CHARS = 4000
MAX_IMAGES = 8
_NAMED_CELLS = 30
_IMAGE_TYPES = ("image/png", "image/jpeg")
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_INDENT = re.compile(r'\A\{\r?\n([ \t]+)"')
# Control characters are escaped in every JSON file; only the others say how it was saved.
_ESCAPED_TEXT = re.compile(r"\\u(?!00[0-7])[0-9a-fA-F]{4}")


@dataclass
class Notebook:
    """A parsed notebook together with the text it came from."""

    raw: str
    document: dict[str, Any]

    @property
    def cells(self) -> list[Cell]:
        return self.document["cells"]

    @property
    def language(self) -> str:
        metadata = self.document.get("metadata")
        for section, key in (("language_info", "name"), ("kernelspec", "language")):
            found = metadata.get(section) if isinstance(metadata, dict) else None
            if isinstance(found, dict) and isinstance(found.get(key), str):
                return found[key]
        return ""

    @property
    def has_ids(self) -> bool:
        """Cell ids came with format 4.5; older notebooks are invalid with them."""
        minor = self.document.get("nbformat_minor")
        return self.document["nbformat"] > 4 or (isinstance(minor, int) and minor >= 5)

    def find(self, name: str) -> int:
        """Index of the cell with this id, or of ``#3``, the third cell. Raises ValueError."""
        matches = [index for index, cell in enumerate(self.cells) if cell.get("id") == name]
        if len(matches) == 1:
            return matches[0]
        if matches:
            numbers = ", ".join(f"#{index + 1}" for index in matches)
            raise ValueError(f"several cells have the id {name}; name one by its number: {numbers}")
        number = re.fullmatch(r"#(\d+)", name)
        if number and 1 <= int(number[1]) <= len(self.cells):
            return int(number[1]) - 1
        known = ", ".join(cell_name(cell, index) for index, cell in enumerate(self.cells[:_NAMED_CELLS]))
        more = ", …" if len(self.cells) > _NAMED_CELLS else ""
        raise ValueError(f"no cell {name}; the notebook has {len(self.cells)} cells: {known}{more}")

    def dump(self) -> str:
        """The notebook as text, laid out the way the file was, so that a diff shows only the change."""
        found = _INDENT.match(self.raw)
        spaced = found is not None or '": ' in self.raw
        layout: dict[str, Any] = {
            "indent": found[1] if found else None,
            "separators": ("," if found else ", ", ": ") if spaced else (",", ":"),
        }
        text = json.dumps(self.document, ensure_ascii=self.raw.isascii() and bool(_ESCAPED_TEXT.search(self.raw)), **layout)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            text = json.dumps(self.document, ensure_ascii=True, **layout)
        if self.raw.endswith("\n"):
            text += "\n"
        return text.replace("\n", "\r\n") if "\r\n" in self.raw else text


def parse_notebook(raw: str) -> Notebook | None:
    """The notebook in ``raw``, or None when it is not one, such as a damaged file or a format before 4."""
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("nbformat"), int) or document["nbformat"] < 4:
        return None
    cells = document.get("cells")
    if not isinstance(cells, list) or not all(isinstance(cell, dict) and _is_text(cell.get("source")) for cell in cells):
        return None
    return Notebook(raw, document)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) or (isinstance(value, list) and all(isinstance(part, str) for part in value))


def text_of(value: Any) -> str:
    """Multi-line text, which notebooks keep as one string or as a list of lines."""
    if isinstance(value, list):
        return "".join(part for part in value if isinstance(part, str))
    return value if isinstance(value, str) else ""


def cell_name(cell: Cell, index: int) -> str:
    name = cell.get("id")
    return name if isinstance(name, str) and name else f"#{index + 1}"


# Keeps an image and says whether it did.
KeepImage = Callable[[bytes, str, str], bool]


def show_cell(cell: Cell, index: int, keep_image: KeepImage) -> str:
    kind = cell.get("cell_type")
    name = cell_name(cell, index)
    count = cell.get("execution_count")
    run = f' run="{count}"' if kind == "code" and isinstance(count, int) else ""
    parts = [f'<cell number="{index + 1}" id="{escape(name)}" type="{escape(str(kind))}"{run}>\n{text_of(cell["source"])}\n</cell>']
    outputs = cell.get("outputs")
    if kind == "code" and isinstance(outputs, list):
        shown = [_show_output(output, keep_image, f"cell-{index + 1}") for output in outputs if isinstance(output, dict)]
        text = "\n".join(filter(None, shown))
        if text:
            parts.append(f"<output>\n{text}\n</output>")
    return "\n".join(parts)


def _show_output(output: dict[str, Any], keep_image: KeepImage, name: str) -> str:
    kind = output.get("output_type")
    if kind == "stream":
        return _printed(text_of(output.get("text")))
    if kind == "error":
        trace = output.get("traceback")
        lines = "\n".join(line for line in trace if isinstance(line, str)) if isinstance(trace, list) else ""
        return _printed(lines or f"{output.get('ename', '')}: {output.get('evalue', '')}")
    data = output.get("data")
    if not isinstance(data, dict):
        return ""
    for media_type in _IMAGE_TYPES:
        if media_type in data:
            return _show_image(text_of(data[media_type]), media_type, keep_image, name)
    if "text/plain" in data:
        return _printed(text_of(data["text/plain"]))
    for media_type, value in data.items():
        if media_type.startswith("text/"):
            return _printed(text_of(value))
    return f"[{', '.join(map(str, data))} not shown]" if data else ""


def _show_image(encoded: str, media_type: str, keep_image: KeepImage, name: str) -> str:
    try:
        content = base64.b64decode(encoded)
        found, suffix, width, height = inspect_image(BytesIO(content))
    except (binascii.Error, ValueError, AttachmentError):
        return f"[{media_type} that cannot be read]"
    kept = keep_image(content, f"{name}{suffix}", found)
    return f"[image {width}x{height}{'' if kept else ', not shown'}]"


def _printed(text: str) -> str:
    """Text as a terminal leaves it: no colours, and only the last state of a progress bar."""
    lines = _ANSI.sub("", text).replace("\r\n", "\n").rstrip("\n").split("\n")
    text = "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1] for line in lines)
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    return f"{text[:half]}\n[… {len(text) - 2 * half} characters left out …]\n{text[-half:]}"


__all__ = ["MAX_IMAGES", "Cell", "Notebook", "cell_name", "parse_notebook", "show_cell", "text_of"]
