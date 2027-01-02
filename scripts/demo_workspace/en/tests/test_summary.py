import unittest
from decimal import Decimal

from ledger.models import Entry
from ledger.summary import balance, by_category


def make_entry(kind: str, amount: str, category: str = "Dining") -> Entry:
    return Entry(id=0, date="2026-12-01", kind=kind, category=category, amount=Decimal(amount))


class SummaryTests(unittest.TestCase):
    def test_empty_balance_is_zero(self) -> None:
        self.assertEqual(balance([]), "0.00")

    def test_balance_is_income_minus_expense(self) -> None:
        entries = [make_entry("income", "100.00"), make_entry("expense", "30.00")]
        self.assertEqual(balance(entries), "70.00")

    def test_balance_keeps_cents_exact(self) -> None:
        entries = [make_entry("expense", "0.10"), make_entry("expense", "0.20"), make_entry("income", "1.00")]
        self.assertEqual(balance(entries), "0.70")

    def test_by_category_only_counts_expenses_sorted_by_total(self) -> None:
        entries = [
            make_entry("expense", "4.20", "Transit"),
            make_entry("expense", "32.10", "Dining"),
            make_entry("income", "500.00", "Freelance"),
            make_entry("expense", "4.20", "Transit"),
        ]
        self.assertEqual(by_category(entries), {"Dining": "32.10", "Transit": "8.40"})
