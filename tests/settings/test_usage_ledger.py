from concurrent.futures import ThreadPoolExecutor

import pytest

from wright.infrastructure.llm.usage_ledger import BudgetExceeded, UsageLedger


def test_hard_cap_serializes_reservations_across_clients(tmp_path):
    path = tmp_path / "usage.sqlite3"

    def reserve(_):
        try:
            return UsageLedger(path).begin(1, .7)
        except BudgetExceeded:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        reservations = [identity for identity in pool.map(reserve, range(4)) if identity]
    assert len(reservations) == 1
    ledger = UsageLedger(path)
    ledger.settle(reservations[0], .1, 100)
    assert ledger.begin(1, .8)
    assert ledger.month()["days"][0]["cost_usd"] == .1


def test_hard_cap_requires_pricing_and_does_not_record_unsent_requests(tmp_path):
    ledger = UsageLedger(tmp_path / "usage.sqlite3")
    with pytest.raises(BudgetExceeded, match="maximum cost"):
        ledger.begin(100, None)
    assert ledger.month()["days"] == []
