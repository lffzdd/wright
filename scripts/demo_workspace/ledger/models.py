"""账目的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

KINDS = ("income", "expense")


@dataclass(frozen=True)
class Entry:
    id: int
    date: str  # YYYY-MM-DD
    kind: str  # income 或 expense
    category: str
    amount: Decimal  # 总是正数，收支方向看 kind
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> Entry:
        kind = data.get("kind")
        if kind not in KINDS:
            raise ValueError(f"kind 必须是 {KINDS} 之一")
        try:
            amount = Decimal(str(data["amount"]))
        except (KeyError, InvalidOperation) as exc:
            raise ValueError("amount 不是有效金额") from exc
        if amount <= 0:
            raise ValueError("amount 必须大于 0")
        category = str(data.get("category", "")).strip()
        if not category:
            raise ValueError("category 不能为空")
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
