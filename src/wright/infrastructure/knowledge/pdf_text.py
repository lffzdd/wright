"""PDF text for the knowledge base, through pypdf."""

from __future__ import annotations

from io import BytesIO

from ...core.lazy_import import lazy_module

# Loaded by the first PDF.
pypdf = lazy_module("pypdf")
pypdf_errors = lazy_module("pypdf.errors")

MAX_PAGES = 500


class PdfTextExtractor:
    """Each page's text under a ``[page N]`` line, so passages say where they came from."""

    suffixes = frozenset({".pdf"})
    text_suffix = ""
    paged = True

    def extract(self, data: bytes) -> str:
        try:
            reader = pypdf.PdfReader(BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise ValueError("the PDF needs a password")
            pages = []
            for number, page in enumerate(reader.pages[:MAX_PAGES], 1):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(f"[page {number}]\n{text}")
        except (pypdf_errors.PdfReadError, OSError, KeyError, TypeError) as exc:
            raise ValueError(f"unreadable PDF: {exc}") from exc
        return "\n\n".join(pages)


__all__ = ["PdfTextExtractor"]
