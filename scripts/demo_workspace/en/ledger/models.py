"""Data model for ledger entries."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

KINDS = ("income", "expense")


@dataclass(frozen=True)
class Entry:
    id: int
    date: str  # YYYY-MM-DD
    kind: str  # income or expense
    category: str
    amount: Decimal  # always positive; direction is determined by kind
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> Entry:
        kind = data.get("kind")
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        try:
            amount = Decimal(str(data["amount"]))
        except (KeyError, InvalidOperation) as exc:
            raise ValueError("amount is not a valid number") from exc
        if amount <= 0:
            raise ValueError("amount must be greater than 0")
        category = str(data.get("category", "")).strip()
        if not category:
            raise ValueError("category cannot be empty")
        return cls(
            id=int(data.get("id", 0)),
            date=str(data["date"]),
            kind=kind,
            category=category,
            amount=amount,
            note=str(data.get("note", "")),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "date": self.date,
            "kind": self.kind,
            "category": self.category,
            "amount": f"{self.amount:.2f}",
            "note": self.note,
        }
