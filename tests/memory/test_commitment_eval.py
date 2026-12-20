from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from commitment_eval import check, due_matches, resolve_due

NOW = datetime(2026, 12, 20, 17, 18, tzinfo=timezone(timedelta(hours=-5)))
CASES = Path(__file__).with_name("commitment_cases.json")


def test_specs_resolve_relative_to_the_run_start():
    assert resolve_due("D+1 15:00", NOW) == "2026-12-21T15:00"
    assert resolve_due("D+3", NOW) == "2026-12-23"
    assert resolve_due("H+2", NOW) == "2026-12-20T19:18"
    assert resolve_due("M+1 1", NOW) == "2027-01-01"
    assert resolve_due("M+1 18", NOW) == "2027-01-18"
    assert resolve_due("2030-03-18", NOW) == "2030-03-18"
    assert resolve_due("", NOW) == ""


@pytest.mark.parametrize(("actual", "spec", "ok"), [
    ("2026-12-21T15:00", "D+1 15:00", True),
    ("2026-12-21T15:30", "D+1 15:00", False),
    ("2026-12-23T09:00", "D+3", True),
    ("2026-12-23", "D+3", True),
    ("2026-12-20T19:25", "H+2", True),
    ("2026-12-20T19:40", "H+2", False),
    ("", "", True),
    ("2026-12-21", "", False),
])
def test_due_matching(actual, spec, ok):
    assert due_matches(actual, spec, NOW) is ok


def _row(commitments, seeded=None, replies=("ok",)):
    return {"id": "X", "run": 1, "now": NOW.isoformat(), "seeded": seeded or {}, "replies": list(replies),
            "commitments": commitments, "error": ""}


def _item(item_id, content, due, status="open"):
    return {"id": item_id, "content": content, "due": due, "status": status}


def test_created_seeded_asks_and_past_due():
    case = {"seed": [{"key": "a", "content": "续签护照", "due": "D+5"}, {"key": "b", "content": "交物业费", "due": "D+3"}],
            "expect": {"created": [{"content": ["房东"], "due": "D+1 15:00"}], "seed": {"b": {"status": "dismissed"}},
                       "asks": True, "no_past_due": True}}
    good = _row([_item("c-1", "续签护照", "2026-12-25"), _item("c-2", "交物业费", "2026-12-23", "dismissed"),
                 _item("c-3", "给房东打电话", "2026-12-21T15:00")], {"a": "c-1", "b": "c-2"}, ["要改哪一个？"])
    assert check(case, good) == []
    bad = _row([_item("c-1", "续签护照", "2026-12-26"), _item("c-2", "交物业费", "2026-12-23"),
                _item("c-3", "给房东打电话", "2026-12-20T08:00")], {"a": "c-1", "b": "c-2"})
    assert check(case, bad) == [
        "missing:房东@D+1 15:00", "seed:a:due:2026-12-26", "seed:b:status:open!=dismissed", "did_not_ask",
        "past_due:2026-12-20T08:00",
    ]


def test_repository_cases_are_well_formed():
    for case in json.loads(CASES.read_text(encoding="utf-8")):
        assert case["say"] and case["expect"] and case["capability"]
        for item in case.get("seed", []):
            resolve_due(item["due"], NOW)
        for item in case["expect"].get("created", []):
            resolve_due(item.get("due", ""), NOW)
