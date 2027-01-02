"""Balance and category totals."""

from __future__ import annotations

from .models import Entry


def balance(entries: list[Entry]) -> str:
    """Income minus expenses."""
    total = 0.0
    for entry in entries:
        value = float(entry.amount)
        total += value if entry.kind == "income" else -value
    return str(total)


def by_category(entries: list[Entry]) -> dict[str, str]:
    """Total spend per expense category, sorted from largest to smallest."""
    totals: dict[str, float] = {}
    for entry in entries:
        if entry.kind == "expense":
            totals[entry.category] = totals.get(entry.category, 0.0) + float(entry.amount)
    ordered = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    return {category: str(total) for category, total in ordered}
