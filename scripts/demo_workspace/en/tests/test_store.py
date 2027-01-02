import tempfile
import unittest
from pathlib import Path

from ledger.store import Store


class StoreTests(unittest.TestCase):
    def test_add_assigns_increasing_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "entries.json")
            first = store.add({"date": "2026-12-01", "kind": "expense", "category": "Dining", "amount": "12.5"})
            second = store.add({"date": "2026-12-02", "kind": "income", "category": "Salary", "amount": "100"})
            self.assertEqual((first.id, second.id), (1, 2))
            self.assertEqual([e.to_dict()["amount"] for e in store.list()], ["12.50", "100.00"])

    def test_delete_removes_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "entries.json")
            entry = store.add({"date": "2026-12-01", "kind": "expense", "category": "Dining", "amount": "1"})
            self.assertTrue(store.delete(entry.id))
            self.assertFalse(store.delete(entry.id))
            self.assertEqual(store.list(), [])

    def test_add_rejects_invalid_entries(self) -> None:
        cases = [
            {"date": "2026-12-01", "kind": "gift", "category": "Dining", "amount": "1"},
            {"date": "2026-12-01", "kind": "expense", "category": "Dining", "amount": "-1"},
            {"date": "2026-12-01", "kind": "expense", "category": "Dining", "amount": "abc"},
            {"date": "2026-12-01", "kind": "expense", "category": " ", "amount": "1"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "entries.json")
            for data in cases:
                with self.assertRaises(ValueError):
                    store.add(data)
