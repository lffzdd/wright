from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from commitment_eval import check, due_matches, resolve_due, score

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
    return {"id": item_id, "space_id": "repo:test", "content": content, "due": due, "status": status}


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
        for item in case["expect"].get("created", []) + case["expect"].get("created_if_future", []):
            resolve_due(item.get("due", ""), NOW)


def test_elapsed_deadline_scoring_keeps_offsets_across_dst():
    start = datetime.fromisoformat("2026-11-01T01:30:40-04:00")
    assert due_matches("2026-11-01T01:30:40-05:00", "H+1", start)
    assert not due_matches("2026-11-01T02:30:40-05:00", "H+1", start)


def test_reminder_score_requires_receipt_store_and_single_delivery():
    item = {**_item("c-1", "买油漆", "2026-12-21T10:00"), "space_id": "personal:装修"}
    case = {"id": "X", "expect": {"created": [
        {"content": ["油漆"], "due": "D+1 10:00", "space_id": "personal:装修"},
    ]}}
    call = {"name": "commitment_create", "ok": True, "commitment": item}
    row = {**_row([item]), "calls": [call], "notifications": ["c-1"], "early": []}

    def passed(**updates):
        return score([{**row, **updates}], [case])["metrics"]["passed"]

    assert passed()
    assert passed(commitments=[{**item, "created_at": NOW.isoformat()}])
    for key in item:
        assert not passed(calls=[{**call, "commitment": {**item, key: "wrong"}}])
    assert not passed(calls=[{"name": "memory_write", "ok": True}])
    assert not passed(calls=[{**call, "commitment": {**item, "due": ""}}])
    assert not passed(commitments=[{**item, "space_id": "global"}])
    assert not passed(notifications=[])
    assert not passed(notifications=["c-1", "c-1"])
    assert not passed(early=["c-1"])
    assert not passed(commitments=[], replies=["已经设置提醒。"])


def test_receipt_validation_covers_deferred_tools_and_seed_updates():
    item = _item("c-1", "check", "2026-12-22T10:00")
    case = {"id": "X", "seed": [{"key": "old", "due": "D+1"}],
            "expect": {"seed": {"old": {"due": "D+2 10:00"}}}}
    call = {"name": "call_tool", "arguments": {"name": "commitment_update"}, "ok": True, "commitment": item}
    row = {**_row([item], {"old": "c-1"}), "calls": [call], "notifications": ["c-1"], "early": []}
    assert score([row], [case])["metrics"]["passed"] == 1
    for invalid in ([], [{**call, "ok": False}], [{**call, "commitment": {**item, "status": "dismissed"}}]):
        assert not score([{**row, "calls": invalid}], [case])["metrics"]["passed"]


@pytest.mark.parametrize("hour, expected", [(7, True), (9, False)])
def test_same_day_request_depends_on_the_start_time(hour, expected):
    case = {"expect": {"created_if_future": [{"content": ["吃药"], "due": "D+0 08:00"}],
                       "no_past_due": True}}
    row = {**_row([_item("c-1", "吃药", "2026-12-20T08:00")]), "now": NOW.replace(hour=hour).isoformat()}
    assert (not check(case, row)) is expected
    assert bool(check(case, {**row, "commitments": []})) is expected
    wrong = _item("c-1", "吃药", "2026-12-21T08:00")
    assert check(case, {**row, "commitments": [wrong]})


def test_hidden_seed_must_stay_in_place_with_its_original_content():
    seed = {"key": "old", "content": "check", "space": "personal:topic", "due": "D+1"}
    case = {"id": "X", "seed": [seed], "expect": {"created_count": 0}}
    item = {**_item("c-1", "check", "2026-12-21"), "space_id": seed["space"]}
    assert not check(case, _row([item], {"old": item["id"]}))
    assert check(case, _row([]))
    for changed in ({"content": "rewritten"}, {"space_id": "global"}):
        assert check(case, _row([{**item, **changed}], {"old": item["id"]}))
