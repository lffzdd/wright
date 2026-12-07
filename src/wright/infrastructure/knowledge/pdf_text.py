"""PDF text for the knowledge base, through pypdf."""

from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_PAGES = 500


class PdfTextExtractor:
    """Each page's text under a ``[page N]`` line, so passages say where they came from."""

    suffixes = frozenset({".pdf"})

    def extract(self, data: bytes) -> str:
        try:
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted:
                raise ValueError("the PDF is encrypted")
            pages = []
            for number, page in enumerate(reader.pages[:MAX_PAGES], 1):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(f"[page {number}]\n{text}")
        except (PdfReadError, OSError, KeyError, TypeError) as exc:
            raise ValueError(f"unreadable PDF: {exc}") from exc
        return "\n\n".join(pages)


__all__ = ["PdfTextExtractor"]
