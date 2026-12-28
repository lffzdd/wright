"""An address as a code for the camera of a phone."""

from __future__ import annotations

from ..core.lazy_import import lazy_module

segno = lazy_module("segno")


def qr_rows(text: str) -> list[str]:
    """One row of the code per line, with ``1`` for the dark squares, without the white edge."""
    return ["".join("1" if dark else "0" for dark in row) for row in segno.make(text, error="m", micro=False).matrix]


def qr_text(text: str) -> str:
    """For a terminal: two rows per line, dark on white whatever the colours of the terminal."""
    rows = qr_rows(text)
    blank = "0" * (len(rows[0]) + 4)
    rows = [blank, blank, *(f"00{row}00" for row in rows), blank, blank]
    if len(rows) % 2:
        rows.append(blank)
    signs = {"00": " ", "01": "▄", "10": "▀", "11": "█"}
    lines = ["".join(signs[a + b] for a, b in zip(rows[at], rows[at + 1], strict=True)) for at in range(0, len(rows), 2)]
    return "\n".join(f"\x1b[30;107m{line}\x1b[0m" for line in lines)


__all__ = ["qr_rows", "qr_text"]
