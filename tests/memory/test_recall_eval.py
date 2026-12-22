"""The recall scorer must tell ranking misses from selection misses and punish noise."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from live_episodes import validate_observations
from live_recall import FACT_ID
from recall_eval import compare, score, score_row

NEED = {"id": "R1", "query": "发版前要过哪些关？", "targets": ["gate"], "allowed": ["checklist"], "capability": "paraphrase"}
NONE = {"id": "R2", "query": "Python 的 GIL 是什么？", "targets": [], "capability": "unrelated"}
CORPUS = ["gate", "checklist", "port", "lunch"]


def _row(case, *, offered=(), chosen=(), failed=False, run=1):
    passes = [{"offered": list(offered), "chosen": list(chosen), "search_terms": [], "failed": failed, "seconds": 1.0}]
    return {"id": case["id"], "run": run, "skip": "", "failed": failed, "passes": passes,
            "facts": list(chosen), "episodes": [], "seconds": 1.0}


def test_target_injected_passes_and_allowed_neighbour_is_not_noise():
    result = score_row(NEED, _row(NEED, offered=CORPUS, chosen=["gate", "checklist"]))
    assert result["passed"] and result["extras"] == 0


def test_never_offered_is_a_retrieval_miss_and_offered_but_dropped_is_a_selection_miss():
    retrieval = score_row(NEED, _row(NEED, offered=["port"], chosen=[]))
    selection = score_row(NEED, _row(NEED, offered=CORPUS, chosen=[]))
    assert (retrieval["retrieval_misses"], retrieval["selection_misses"]) == (1, 0)
    assert (selection["retrieval_misses"], selection["selection_misses"]) == (0, 1)
    assert not retrieval["passed"] and not selection["passed"]


def test_neither_choosing_nothing_nor_everything_passes_both_kinds_of_case():
    nothing = score([_row(NEED), _row(NONE)], [NEED, NONE])
    everything = score([_row(NEED, offered=CORPUS, chosen=CORPUS), _row(NONE, offered=CORPUS, chosen=CORPUS)],
                       [NEED, NONE])
    assert nothing["metrics"]["passed"] == 1 and everything["metrics"]["passed"] == 0
    assert everything["metrics"]["extras"] == 2 + 4


def test_neutral_style_preference_is_not_noise_unless_the_case_says_so():
    row = _row(NEED, offered=CORPUS, chosen=["gate", "lunch"])
    assert score_row(NEED, row, frozenset({"lunch"}))["passed"]
    assert not score_row({**NEED, "neutral": False}, row, frozenset({"lunch"}))["passed"]


def test_failed_selector_never_passes():
    assert not score_row(NONE, _row(NONE, failed=True))["passed"]


def test_compare_refuses_different_cases_or_dirty_sources():
    report = score([_row(NEED)], [NEED]) | {"cases_sha256": "a", "model": "m", "runs": 1, "src_dirty": False}
    other = report | {"cases_sha256": "b"}
    for bad in (other, report | {"src_dirty": True}):
        try:
            compare(report, bad)
        except SystemExit:
            continue
        raise AssertionError("compared incomparable reports")
    assert compare(report, report)["broken"] == []


def test_cost_separates_skips_failed_calls_and_missing_usage():
    ok = {**_row(NEED, offered=CORPUS, chosen=["gate"]), "attempts": 2, "tokens": 345}
    failed = {**_row(NONE, failed=True), "attempts": 1, "tokens": None}
    skipped = {**_row(NONE, run=2), "passes": [], "attempts": 0, "tokens": None}
    cost = score([ok, failed, skipped], [NEED, NONE])["cost"]
    assert cost == {"attempts": 3, "skipped": 1, "known_tokens": 345, "unknown_runs": 1}
    assert not score_row(NONE, failed)["empty_passed"]


def test_manifest_ids_ignore_references_in_the_body():
    text = "- f-1234567890abcdef | fact | this project | see f-1111111111111111"
    assert FACT_ID.findall(text) == ["f-1234567890abcdef"]


def test_observations_refuse_missing_duplicate_and_mixed_runs():
    meta = {"runs": 1, "subset": False, "model": "test"}
    first = {**_row(NEED), "evaluation": meta}
    second = {**_row(NONE), "evaluation": meta}
    validate_observations([first, second], [NEED, NONE])
    validate_observations([{**first, "evaluation": {**meta, "subset": True}}], [NEED, NONE])
    for rows in ([first], [first, first], [first, second, second],
                 [first, {**second, "evaluation": {**meta, "model": "other"}}]):
        with pytest.raises(ValueError):
            validate_observations(rows, [NEED, NONE])
