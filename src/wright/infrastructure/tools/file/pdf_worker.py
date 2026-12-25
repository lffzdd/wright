"""Draws PDF pages in a process of its own: a broken file may crash PDFium, and PDFium is not thread-safe.

Run by path, without the rest of Wright. The PDF comes on stdin and page
numbers (from 0) as arguments; each page goes out as one line of JSON.
"""

from __future__ import annotations

import base64
import io
import json
import sys

import pypdfium2

# What vision models look at without scaling the picture down.
LONG_SIDE = 1568


def main() -> None:
    document = pypdfium2.PdfDocument(sys.stdin.buffer.read())
    for number in map(int, sys.argv[1:]):
        try:
            page = document[number]
            picture = page.render(scale=LONG_SIDE / max(*page.get_size(), 1)).to_pil().convert("RGB")
            data = io.BytesIO()
            picture.save(data, "JPEG", quality=85)
            line = {"page": number, "jpeg": base64.b64encode(data.getvalue()).decode()}
        except Exception as exc:
            line = {"page": number, "error": str(exc)}
        print(json.dumps(line), flush=True)


if __name__ == "__main__":
    main()
