"""The part of a long line worth showing."""


def around(line: str, column: int, size: int) -> str:
    """``size`` characters of ``line`` near a match at ``column`` (from 1); a minified file is one line."""
    if len(line) <= size:
        return line
    start = max(0, min(column - 1 - size // 4, len(line) - size))
    end = start + size
    return f"{'…' if start else ''}{line[start:end]}{'…' if end < len(line) else ''}"


__all__ = ["around"]
