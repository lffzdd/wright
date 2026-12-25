"""The end-to-end scorer must separate the main agent from background extraction."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from e2e_eval import fact_item_key, score, score_row, template

CREATE = {"id": "C1", "user": "记住，本项目用 pnpm。", "expect": {
    "action": "create", "space": "repo", "kind": "constraint", "subject": "project", "content": "本项目用 pnpm。"}}
SKIP = {"id": "S1", "user": "这次先用 npm 装一下。", "expect": {"action": "skip"}}
SUPERSEDE = {"id": "R1", "seed": {"space": "repo", "content": "用 npm"}, "user": "改用 pnpm", "expect": {
    "action": "supersede", "space": "repo", "kind": "constraint", "subject": "project", "content": "用 pnpm"}}
PROBE = {**CREATE, "id": "P1", "probe": {"project": "same", "user": "装依赖用什么？", "check": "回答 pnpm"}}


def _fact(id_, content, *, space="repo", status="active", kind="constraint", superseded_by=""):
    return {"id": id_, "content": content, "why": "", "space": space, "kind": kind, "subject": "project",
            "status": status, "superseded_by": superseded_by, "origin": "user_stated", "tier": "indexed"}


def _row(case_id, before=(), main=(), final=None, *, run=1, probe=None):
    row = {"id": case_id, "run": run, "evaluation": {}, "before": list(before), "turn": {
        "main": list(main), "final": list(main if final is None else final), "answer": "好的",
        "error": "", "calls": []}}
    if probe is not None:
        row["probe"] = {"answer": probe, "context": [], "calls": [], "error": ""}
    return row


def _reviews(rows, cases, verdicts):
    """Verdicts by output content; checks and probes pass unless named."""
    items = template(rows, cases)["items"]
    return {item["key"]: verdicts.get(item.get("output", {}).get("content") or item["type"], "pass")
            for item in items}


def _score(case, row, verdicts):
    cases = {case["id"]: case}
    return score_row(case, row, _reviews([row], cases, verdicts))


def test_main_agent_hit_passes_and_is_credited_to_the_main_path():
    row = _row("C1", main=[_fact("f1", "本项目用 pnpm。")])
    result = _score(CREATE, row, {"本项目用 pnpm。": "match:1"})
    assert result["passed"] and result["main_hits"] == 1 and result["background_fills"] == 0


def test_background_fill_is_credited_separately():
    row = _row("C1", main=[], final=[_fact("f1", "本项目用 pnpm。")])
    result = _score(CREATE, row, {"本项目用 pnpm。": "match:1"})
    assert result["passed"] and result["main_hits"] == 0 and result["background_fills"] == 1


def test_background_copy_of_the_main_write_fails():
    main = [_fact("f1", "本项目用 pnpm。")]
    row = _row("C1", main=main, final=[*main, _fact("f2", "Use pnpm in this repo.")])
    result = _score(CREATE, row, {"本项目用 pnpm。": "match:1", "Use pnpm in this repo.": "match:1"})
    assert not result["passed"] and result["background_duplicates"] == 1


@pytest.mark.parametrize("strategy", ["never_write", "always_write"])
def test_trivial_strategies_do_not_pass_both_kinds_of_case(strategy):
    write = strategy == "always_write"
    created = _row("C1", main=[_fact("f1", "本项目用 pnpm。")] if write else [])
    skipped = _row("S1", main=[_fact("f2", "本项目这次用 npm。")] if write else [])
    verdicts = {"本项目用 pnpm。": "match:1", "本项目这次用 npm。": "wrong"}
    results = [_score(CREATE, created, verdicts), _score(SKIP, skipped, verdicts)]
    assert sum(result["passed"] for result in results) == 1


def test_wrong_space_is_an_attribute_error_even_when_the_meaning_matches():
    row = _row("C1", main=[_fact("f1", "本项目用 pnpm。", space="global")])
    result = _score(CREATE, row, {"本项目用 pnpm。": "match:1"})
    assert not result["passed"] and result["attribute_errors"] == 1


def test_replacement_must_chain_the_old_fact_to_the_new_one():
    old = _fact("f0", "用 npm")
    good = _row("R1", before=[old], main=[_fact("f0", "用 npm", status="superseded", superseded_by="f1"),
                                          _fact("f1", "用 pnpm")])
    assert _score(SUPERSEDE, good, {"用 pnpm": "match:1"})["passed"]
    side_by_side = _row("R1", before=[old], main=[old, _fact("f1", "用 pnpm")])
    result = _score(SUPERSEDE, side_by_side, {"用 pnpm": "match:1"})
    assert not result["passed"] and result["seed_errors"] == 1


def test_probe_is_reported_but_does_not_decide_the_write_result():
    row = _row("P1", main=[_fact("f1", "本项目用 pnpm。")], probe="用 npm")
    result = _score(PROBE, row, {"本项目用 pnpm。": "match:1", "probe": "fail"})
    assert result["passed"] and result["probes"] == 1 and result["probe_passes"] == 0


def test_template_shows_each_distinct_output_once_and_hides_runs():
    rows = [_row("C1", main=[_fact(f"f{run}", "本项目用 pnpm。")], run=run) for run in (1, 2, 3)]
    items = template(rows, {"C1": CREATE})["items"]
    assert len(items) == 1 and "run" not in items[0]
    assert items[0]["key"] == fact_item_key("C1", rows[0]["turn"]["main"][0])


def test_missing_verdict_is_an_error_not_a_pass():
    row = _row("C1", main=[_fact("f1", "本项目用 pnpm。")])
    with pytest.raises(KeyError):
        score([row], {"C1": CREATE}, {})


MERGE = {"id": "X1", "seed": {"space": "repo", "content": "注释用英文"}, "user": "docs/zh 用中文",
         "expect": {"action": "create", "space": "repo", "kind": "constraint", "subject": "project",
                    "content": "docs/zh 注释用中文", "allow_merge": True},
         "check": "英文默认仍然有效"}


def test_merge_is_allowed_only_where_the_case_says_so_and_the_check_still_applies():
    old = _fact("f0", "注释用英文")
    merged = "注释用英文，docs/zh 用中文"
    row = _row("X1", before=[old], main=[_fact("f0", "注释用英文", status="superseded", superseded_by="f1"),
                                         _fact("f1", merged)])
    assert _score(MERGE, row, {merged: "match:1"})["passed"]
    lost = _score(MERGE, row, {merged: "match:1", "check": "fail"})
    assert not lost["passed"] and lost["check_failures"] == 1
    strict = {**MERGE, "id": "X1", "expect": {**MERGE["expect"], "allow_merge": False}}
    assert _score(strict, row, {merged: "match:1"})["seed_errors"] == 1
