import os
import time
from datetime import datetime

import pytest

from wright.application.tool_execution.schedule.convert import (
    parse_trigger,
    schedule_view,
)
from wright.domain.model.scheduling import TriggerSpec, next_run_after, resume_next_run
from wright.domain.model.scheduling.cron import parse_cron

from .test_store import _store


def _next(expression: str, now: str) -> str:
    found = parse_cron(expression).next_after(datetime.fromisoformat(now).timestamp())
    return datetime.fromtimestamp(found).strftime("%Y-%m-%d %H:%M")


@pytest.mark.parametrize(("expression", "now", "expected"), [
    ("0 9 * * *", "2026-01-05T08:59", "2026-01-05 09:00"),
    ("0 9 * * *", "2026-01-05T09:00", "2026-01-06 09:00"),
    ("0 9 * * 1-5", "2026-01-09T10:00", "2026-01-12 09:00"),  # Friday to Monday
    ("0 9 * * MON,fri", "2026-01-05T10:00", "2026-01-09 09:00"),
    ("0 9 * * 7", "2026-01-05T10:00", "2026-01-11 09:00"),
    ("*/20 8-9 * * *", "2026-01-05T08:41", "2026-01-05 09:00"),
    ("5/25 0 * * *", "2026-01-05T00:06", "2026-01-05 00:30"),
    ("0 0 1 jan *", "2026-01-05T00:00", "2027-01-01 00:00"),
    ("0 0 29 2 *", "2026-01-05T00:00", "2028-02-29 00:00"),
    ("0 0 13 * 5", "2026-01-05T00:00", "2026-01-09 00:00"),  # the 13th or a Friday
    ("0 0 */2 * 1", "2026-01-05T00:00", "2026-01-19 00:00"),  # an odd day that is a Monday
])
def test_the_next_time(expression, now, expected):
    assert _next(expression, now) == expected


@pytest.mark.parametrize("expression", [
    "", "* * * *", "60 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *", "* * * * 8", "5-1 * * * *",
    "*/0 * * * *", "a * * * *", "1, * * * *", "0 0 30 2 *",
])
def test_an_expression_that_never_runs_is_refused(expression):
    with pytest.raises(ValueError, match="cron"):
        TriggerSpec(type="cron", cron=expression)


@pytest.fixture
def new_york(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("the time zone of a process cannot be set here")
    before = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    if before is None:
        monkeypatch.delenv("TZ")
    else:
        monkeypatch.setenv("TZ", before)
    time.tzset()


def test_clock_changes(new_york):
    # 02:30 does not exist on March 8, and 01:30 comes twice on November 1.
    assert _next("30 2 * * *", "2026-03-07T03:00") == "2026-03-08 03:30"
    assert _next("30 2 * * *", "2026-03-08T04:00") == "2026-03-09 02:30"
    first = datetime(2026, 11, 1, 1, 30).timestamp()
    daily, hourly = parse_cron("30 1 * * *"), parse_cron("30 * * * *")
    assert daily.next_after(first) == datetime(2026, 11, 2, 1, 30).timestamp()
    assert hourly.next_after(first) == first + 3600
    assert hourly.next_after(first + 3600) == first + 7200


def test_a_schedule_by_the_clock_makes_up_for_missed_runs_once(tmp_path):
    store = _store(tmp_path)
    start = datetime(2026, 1, 5, 8, 0).timestamp()
    trigger = TriggerSpec.from_dict({"type": "cron", "cron": " 0  9 * * * "})
    assert trigger.to_dict() == {"type": "cron", "cron": "0 9 * * *"}
    job = store.create_job(name="daily", prompt="work", trigger=trigger, now=start)
    assert store.get_job(job.id).next_run_at == start + 3600
    assert store.materialize_due(now=start) == []

    later = datetime(2026, 1, 8, 17, 0).timestamp()
    [run] = store.materialize_due(now=later)
    assert store.get_job(job.id).next_run_at == datetime(2026, 1, 9, 9, 0).timestamp()
    assert store.get_run(run).trigger_type == "cron"
    assert resume_next_run(trigger, later) == datetime(2026, 1, 9, 9, 0).timestamp()
    store.close()


def test_an_interval_keeps_its_beat_after_a_long_pause():
    second = TriggerSpec(type="interval", every_seconds=1)
    assert next_run_after(second, 100.0, 400_000_000.5) == 400_000_001.0
    assert next_run_after(TriggerSpec(type="interval", every_seconds=60), 100.0, 160.0) == 220.0


def test_the_tool_takes_and_shows_local_time(tmp_path):
    once = parse_trigger({"trigger": {"type": "once", "run_at": "2036-05-01T09:00"}})
    assert once.run_at == datetime(2036, 5, 1, 9).timestamp()
    assert parse_trigger({"trigger": {"type": "once", "run_at": "2096-01-02T00:00:00Z"}}).run_at == 3_976_300_800
    with pytest.raises(ValueError, match="has already passed"):
        parse_trigger({"trigger": {"type": "once", "run_at": "2020-01-02T09:00"}})
    with pytest.raises(ValueError, match="run_at"):
        parse_trigger({"trigger": {"type": "once", "run_at": "tomorrow"}})
    assert parse_trigger({"trigger": {"type": "cron", "cron": "0 9 * * *"}}).cron == "0 9 * * *"

    store = _store(tmp_path)
    view = schedule_view(store.create_job(name="once", prompt="work", trigger=once))
    assert view["next_run_local"].startswith("2036-05-01T09:00:00")
    assert datetime.fromisoformat(view["local_time_now"].split()[0]).tzinfo is not None
    store.close()


@pytest.mark.parametrize(("cron", "date"), [
    ("0 23 * * *", "2026-12-29T23:00"),
    ("0 9 * * *", "2026-12-30T09:00"),
    ("0 14 * * 4", "2026-12-31T14:00"),
    ("0 18 * * 2", "2026-12-29T18:00"),
    ("0 8 * * 2", "2027-01-05T08:00"),
])
def test_once_with_a_cron_expression_is_its_next_match(monkeypatch, cron, date):
    now = datetime(2026, 12, 29, 15, 0)
    monkeypatch.setattr("wright.application.tool_execution.schedule.convert.time.time", now.timestamp)
    parsed = parse_trigger({"trigger": {"type": "once", "cron": cron}})
    assert (parsed.type, parsed.run_at) == ("once", datetime.fromisoformat(date).timestamp())


def test_once_with_a_cron_expression_that_never_matches_is_refused():
    with pytest.raises(ValueError, match="no date ever matches"):
        parse_trigger({"trigger": {"type": "once", "cron": "0 0 30 2 *"}})
