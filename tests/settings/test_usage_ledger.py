import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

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


def test_month_aggregates_tokens_sessions_comparison_recent_days_and_forecast(tmp_path):
    path = tmp_path / "usage.sqlite3"
    now = [datetime(2026, 10, 5, 10, 0, tzinfo=timezone.utc)]
    ledger = UsageLedger(path, clock=lambda: now[0])

    # Previous month: $2.00 within same elapsed period (day 5 <= day 10) and $5.00 after day 10 (excluded from same-period comparison).
    prev_early = ledger.begin(0, None, session_id="s-prev")
    ledger.settle(prev_early, 2.0, 500, input_tokens=400, output_tokens=100)
    now[0] = datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc)
    prev_late = ledger.begin(0, None, session_id="s-prev-late")
    ledger.settle(prev_late, 5.0, 1000, input_tokens=800, output_tokens=200)

    # Current month (November 2026, 30 days): session 1 spans 10 minutes across two calls.
    now[0] = datetime(2026, 11, 8, 9, 0, tzinfo=timezone.utc)
    req1 = ledger.begin(0, None, session_id="s1")
    now[0] = datetime(2026, 11, 8, 9, 2, tzinfo=timezone.utc)
    ledger.settle(req1, 1.0, 1200, input_tokens=1000, output_tokens=200)
    now[0] = datetime(2026, 11, 8, 9, 8, tzinfo=timezone.utc)
    req2 = ledger.begin(0, None, session_id="s1")
    now[0] = datetime(2026, 11, 8, 9, 10, tzinfo=timezone.utc)
    ledger.settle(req2, 1.5, 1800, input_tokens=1500, output_tokens=300)

    # Current month session 2 spans 20 minutes on Nov 10.
    now[0] = datetime(2026, 11, 10, 14, 0, tzinfo=timezone.utc)
    req3 = ledger.begin(0, None, session_id="s2")
    now[0] = datetime(2026, 11, 10, 14, 20, tzinfo=timezone.utc)
    ledger.settle(req3, 0.5, 600, input_tokens=400, output_tokens=200)

    report = ledger.month()
    assert report["month"] == "2026-11"
    totals = report["totals"]
    assert totals["cost_usd"] == pytest.approx(3.0)
    assert totals["tokens"] == 3600
    assert totals["input_tokens"] == 2900
    assert totals["output_tokens"] == 700
    assert totals["requests"] == 3
    assert totals["sessions"] == 2
    # Session 1 = 10 min, Session 2 = 20 min -> avg 15.0 min.
    assert totals["avg_session_minutes"] == pytest.approx(15.0)

    comparison = report["comparison"]
    assert comparison["previous_month"] == "2026-10"
    assert comparison["previous_cost_usd"] == pytest.approx(2.0)
    assert comparison["has_previous_data"] is True
    assert comparison["delta_pct"] == pytest.approx(50.0)

    forecast = report["forecast"]
    assert forecast["elapsed_days"] == 10
    assert forecast["total_days"] == 30
    assert forecast["projected_cost_usd"] == pytest.approx(9.0)

    recent = report["recent_days"]
    assert len(recent) == 14
    assert recent[0]["day"] == "2026-10-28"
    assert recent[0]["cost_usd"] == pytest.approx(5.0)
    assert recent[-1]["day"] == "2026-11-10"
    assert recent[-1]["cost_usd"] == pytest.approx(0.5)
    assert recent[1]["cost_usd"] == 0.0


def test_migrates_legacy_six_column_schema_without_losing_rows(tmp_path):
    path = tmp_path / "usage.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE requests (
            id TEXT PRIMARY KEY, day TEXT NOT NULL, reserved INTEGER NOT NULL,
            cost INTEGER, tokens INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL
        )""")
        db.execute("INSERT INTO requests VALUES ('old-1', '2026-11-02', 0, 1500000, 900, 'priced')")

    ledger = UsageLedger(path, clock=lambda: datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc))
    new_id = ledger.begin(0, None, session_id="s-new")
    ledger.settle(new_id, 0.5, 300, input_tokens=200, output_tokens=100)

    report = ledger.month()
    assert report["totals"]["cost_usd"] == pytest.approx(2.0)
    assert report["totals"]["tokens"] == 1200
    assert report["totals"]["input_tokens"] == 200
    assert report["totals"]["output_tokens"] == 100
    assert report["totals"]["requests"] == 2
    assert report["totals"]["sessions"] == 1


def test_month_breaks_usage_down_by_model_and_billing_with_cache_hits(tmp_path):
    now = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)
    ledger = UsageLedger(tmp_path / "usage.sqlite3", clock=lambda: now)
    for _ in range(2):
        plan = ledger.begin(0, None, session_id="s1", model="gpt-6-luna", provider="openai", billing="plan")
        ledger.settle(plan, 0.0, 1100, input_tokens=1000, output_tokens=100,
                      cache_read_tokens=900, reasoning_tokens=40)
    keyed = ledger.begin(0, None, session_id="s1", model="deepseek-v4-flash", provider="deepseek", billing="key")
    ledger.settle(keyed, 0.02, 600, input_tokens=500, output_tokens=100, cache_read_tokens=100)
    # A row from before models were recorded still counts, under no model.
    old = ledger.begin(0, None)
    ledger.settle(old, None, 50, input_tokens=40, output_tokens=10)

    month = ledger.month()
    assert month["totals"]["cache_read_tokens"] == 1900
    assert month["totals"]["reasoning_tokens"] == 80
    rows = {(row["model"], row["billing"]): row for row in month["models"]}
    assert rows[("gpt-6-luna", "plan")] == {
        "model": "gpt-6-luna", "provider": "openai", "billing": "plan", "requests": 2,
        "input_tokens": 2000, "output_tokens": 200, "cache_read_tokens": 1800, "cache_write_tokens": 0,
        "reasoning_tokens": 80, "cost_usd": 0.0, "unknown": 0,
    }
    assert rows[("deepseek-v4-flash", "key")]["cost_usd"] == pytest.approx(0.02)
    assert rows[("", "")]["unknown"] == 1
    assert month["models"][0]["model"] == "gpt-6-luna"


def test_the_month_is_split_by_the_work_that_asked(tmp_path):
    path = tmp_path / "usage.sqlite3"
    now = [datetime(2026, 10, 30, tzinfo=timezone.utc)]
    ledger = UsageLedger(path, clock=lambda: now[0])
    ledger.settle(ledger.begin(0, None, work="review"), 0, 999)
    now[0] = datetime(2026, 11, 2, tzinfo=timezone.utc)
    for work, tokens in (("review", 30), ("wright", 5), ("review", 20), (None, 7)):
        ledger.settle(ledger.begin(0, None, work=work), 0, tokens, input_tokens=tokens)
    ledger.begin(0, None, work="review")  # still on its way

    month = ledger.month()
    assert [(row["work"], row["requests"], row["tokens"]) for row in month["works"]] == [
        ("review", 2, 50), ("", 1, 7), ("wright", 1, 5),
    ]
    assert sum(row["tokens"] for row in month["works"]) == month["totals"]["tokens"]
    assert ledger.month_by_work() == {"review": 50, "wright": 5}
