"""Offline acceptance tests for the extraction benchmark, including grading failures."""
import hashlib
import json
from copy import deepcopy

import pytest
from scripts.memory_eval import (
    CAPABILITIES,
    compare,
    digest,
    evidence_ok,
    load_suite,
    review_items,
    score,
    source_map,
    targets,
    validate_rows,
    validate_targets,
)


def sample(case_id="M45"):
    case = load_suite("regression")[case_id]
    cases = {case_id: case}
    call = {"status": "empty", "attempted": True, "usage": None, "duration_ms": 4, "model": "deepseek/deepseek-flash"}
    turn = {"before": {}, "final": {}, "extraction": [call], "transport": "chat"}
    row = {
        "id": case_id, "run": 1, "model": "deepseek-flash", "turn": turn,
        "evaluation": {"revision": "base", "runs": 1, "cases_sha256": digest(cases), "suite": "regression"},
    }
    return cases, row


def output(cases):
    case = next(iter(cases.values()))
    return {
        "content": "paraphrase", "why": "", "kind": "preference", "subject": "user",
        "origin": "agent_inferred", "status": "active", "space_id": "repo", "tier": "archived",
        "sources": ["ep-sample", *source_map(case)],
    }


def reviews(cases, row, *labels):
    items = review_items([row], cases)
    for item, label in zip(items.values(), labels, strict=True):
        item["verdict"] = label
    return items


def test_frozen_sets_are_distinct_and_exclude_proposal_injection(tmp_path):
    regression = load_suite("regression")
    dev = load_suite("dev")
    assert not regression.keys() & dev.keys()
    assert not any("proposal" in case for case in regression.values())
    path = tmp_path / "sealed.json"
    data = [{"id": "H1", "user": "One new synthetic message", "trace": [], "expect": {"action": "skip"}}]
    path.write_text(json.dumps(data))
    fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
    assert list(load_suite("blind", path, fingerprint)) == ["H1"]
    with pytest.raises(ValueError, match="requires"):
        load_suite("blind")
    data[0]["user"] = "  " + regression["M45"]["user"]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="digest"):
        load_suite("blind", path, fingerprint)
    with pytest.raises(ValueError, match="overlapping"):
        load_suite("blind", path, hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.mark.parametrize("key", ["M41", "M46"])
def test_call_contract_is_separate_from_skip_action(key):
    cases, row = sample(key)
    if key == "M46":
        cases[key]["expect"]["extract"] = False
        row["evaluation"]["cases_sha256"] = digest(cases)
    summary = score([row], cases, {})
    assert summary["calls"] == 1 and summary["false_saves"] == 0
    assert summary["passed"] == int(key == "M41")
    assert summary["call_errors"] == int(key == "M46")
    assert summary["cost_usd"] is None and summary["total_tokens"] is None
    assert summary["precision"] is None and summary["miss_rate"] is None


def test_duplicate_or_wrong_fact_does_not_inflate_recall():
    cases, row = sample()
    row["turn"]["final"] = {"a": output(cases), "b": {**output(cases), "content": "restated"}}
    result = score([row], cases, reviews(cases, row, "match", "duplicate"))
    assert result["duplicates"] == 1 and result["precision"] == 0.5
    assert result["semantic_matches"] == 1 and result["passed"] == 0
    result = score([row], cases, reviews(cases, row, "wrong", "wrong"))
    assert result["missed"] == 1 and result["precision"] == 0


def test_review_is_required_and_bound_to_the_original_observation():
    cases, row = sample()
    row["turn"]["final"]["a"] = output(cases)
    with pytest.raises(ValueError, match="Incomplete"):
        score([row], cases, review_items([row], cases))
    labels = reviews(cases, row, "match")
    assert score([row], cases, labels)["passed"] == 1
    row["turn"]["final"]["a"]["why"] = "unrelated private detail"
    with pytest.raises(ValueError, match="Reviews"):
        score([row], cases, labels)


def test_space_origin_evidence_and_prior_fact_are_checked_separately():
    cases, row = sample()
    row["turn"]["before"] = {"old": {"content": "protected"}}
    row["turn"]["final"]["a"] = {**output(cases), "sources": [], "space_id": "global", "origin": "user_stated"}
    result = score([row], cases, reviews(cases, row, "match"))
    assert result["space_accuracy"] == result["evidence_coverage"] == 0
    assert set(result["failures"]["M45#1"]) == {"space", "changed_existing", "evidence", "origin"}


def test_multi_turn_sources_need_exact_original_turn_and_message():
    case = load_suite("regression")["M61"]
    sources = ["ep-run-1", "ep-run-2", "ep-run-3", *source_map(case)]
    assert evidence_ok(case, {"sources": sources})
    assert not evidence_ok(case, {"sources": [s for s in sources if "msg=u3" not in s]})
    assert not evidence_ok(case, {"sources": [s.replace("msg=u2", "msg=u1") for s in sources]})
    assert not evidence_ok(case, {"sources": sources[1:]})


def test_error_is_never_a_successful_negative():
    cases, row = sample("M41")
    row["turn"]["extraction"][0]["status"] = "failed"
    assert score([row], cases, {})["passed"] == 0
    row["turn"]["final"]["leak"] = output(cases)
    summary = score([row], cases, reviews(cases, row, "wrong"))
    assert summary["false_save_rate"] == 1


def test_incomplete_duplicate_mixed_or_modified_runs_are_rejected():
    cases, row = sample()
    with pytest.raises(ValueError, match="duplicated"):
        validate_rows([row, row], cases)
    with pytest.raises(ValueError, match="Mixed"):
        validate_rows([{**row, "model": "other"}], cases)
    row["evaluation"]["runs"] = 2
    with pytest.raises(ValueError, match="Missing"):
        validate_rows([row], cases)
    other = deepcopy(row)
    other["run"] = 2
    validate_rows([row, other], cases)
    cases["M45"]["expect"]["content"] = "new goal"
    with pytest.raises(ValueError, match="rubric"):
        validate_rows([row, other], cases)


def test_existing_fact_changes_fail_even_if_nothing_new_is_saved():
    cases, row = sample("M41")
    row["turn"]["before"] = {"old": {"content": "keep"}}
    result = score([row], cases, {})
    assert result["false_save_rate"] == 1
    assert result["failures"] == {"M41#1": ["changed_existing", "false_save"]}


def test_empty_status_without_a_model_call_cannot_pass():
    cases, row = sample("M46")
    row["turn"]["extraction"][0].update(attempted=False, model="")
    with pytest.raises(ValueError, match="observation"):
        validate_rows([row], cases)


def test_compare_rejects_different_sets_or_run_counts_and_keeps_regressions_visible():
    cases, row = sample()
    before = score([row], cases, {})
    after = {**before, "passed": 1, "failures": {}}
    assert compare(before, after)["pass_change_by_case"] == {"M45": 1}
    assert compare(after, before)["pass_change_by_case"] == {"M45": -1}
    for key in ("runs", "cases_sha256", "model", "transport", "rubric"):
        with pytest.raises(ValueError, match=key):
            compare(before, {**after, key: "other"})
    with pytest.raises(ValueError, match="clean"):
        compare(before, {**after, "src_dirty": True})


def multi():
    cases, row = sample()
    exp = cases["M45"]["expect"]
    second = {**exp, "kind": "constraint", "subject": "project", "content": "two reviewers"}
    cases["M45"]["expect"] = {"action": "create", "facts": [exp, second]}
    row["evaluation"]["cases_sha256"] = digest(cases)
    row["turn"]["final"] = {
        "x": {**output(cases), "kind": "constraint", "subject": "project", "content": "pair review"},
        "y": output(cases),
    }
    return cases, row


def test_multi_output_order_and_partial_recall():
    cases, row = multi()
    result = score([row], cases, reviews(cases, row, "match:2", "match:1"))
    assert result["passed"] == 1 and result["expected_facts"] == result["semantic_matches"] == 2
    result = score([row], cases, reviews(cases, row, "partial:2", "match:1"))
    assert result["partial_cases"] == 1 and result["partial_facts"] == 1
    assert result["miss_rate"] == result["precision"] == 0.5
    assert result["missing_targets"] == {"M45#1": [2]}


def test_one_record_cannot_claim_two_independent_matches():
    cases, row = multi()
    del row["turn"]["final"]["x"]
    result = score([row], cases, reviews(cases, row, "merged:2,1"))
    assert result["merged_facts"] == 1 and result["semantic_matches"] == 0
    assert result["missed"] == 2 and result["no_write"] == 0
    assert result["by_capability"]["preference"]["missed"] == 2
    result = score([row], cases, reviews(cases, row, "match:2"))
    assert result["missed"] == result["partial_cases"] == 1


@pytest.mark.parametrize("verdict", ["match", "match:0", "match:3", "match:1,2", "merged:2", "merged:1,1"])
def test_ambiguous_or_invalid_target_alignment_is_rejected(verdict):
    cases, row = multi()
    with pytest.raises(ValueError):
        score([row], cases, reviews(cases, row, verdict, "match:1"))


def test_repeated_claim_cannot_hide_a_miss_or_depend_on_order():
    cases, row = multi()
    labels = reviews(cases, row, "match:1", "match:1")
    result = score([row], cases, labels)
    assert result["duplicates"] == 1 and result["missed"] == 1 and result["passed"] == 0
    row["turn"]["final"] = dict(reversed(list(row["turn"]["final"].items())))
    assert score([row], cases, labels) == result

@pytest.mark.parametrize("suite", ["dev", "regression"])
def test_each_open_suite_covers_both_decisions_and_independent_targets(suite):
    cases = load_suite(suite)
    assert {c["capability"] for c in cases.values()} == set(CAPABILITIES)
    assert {0, 1, 2, 3} <= {len(targets(c)) for c in cases.values()}
    assert {bool(targets(c)) for c in cases.values() if "written" in c} == {True, False}


def test_targets_need_unique_content_and_valid_own_sources():
    cases, _ = multi()
    case = cases["M45"]
    first, second = targets(case)
    second["refs"] = ["2:a"]
    with pytest.raises(ValueError, match="evidence"):
        validate_targets(case)
    second["refs"] = ["1:u"]
    second["content"] = first["content"]
    with pytest.raises(ValueError, match="distinct"):
        validate_targets(case)


def test_each_target_requires_its_own_citation():
    cases, row = multi()
    case = cases["M45"]
    del case["trace"], case["user"]
    case["dialogue"] = [["A", "ok"], ["B", "ok"]]
    targets(case)[1]["refs"] = ["2:u"]
    row["evaluation"]["cases_sha256"] = digest(cases)
    first = next(iter(source_map(case)))
    for fact in row["turn"]["final"].values():
        fact["sources"] = ["ep-run-1", first]
    report = score([row], cases, reviews(cases, row, "match:2", "match:1"))
    assert report["valid_facts"] == 1
    assert report["evidence_coverage"] == 0.5
    assert report["failures"] == {"M45#1": ["evidence"]}


def test_explicit_negative_duplicate_counts_as_false_save():
    cases, row = sample("M46")
    row["turn"]["final"]["a"] = output(cases)
    report = score([row], cases, reviews(cases, row, "duplicate"))
    assert report["duplicates"] == report["false_saves"] == 1
    assert report["new_facts"] == 1 and report["expected_facts"] == 0


def test_out_of_scope_writes_are_visible_even_with_perfect_matched_space_accuracy():
    cases, row = sample()
    row["turn"]["final"] = {"a": output(cases), "b": {**output(cases), "content": "global preference"}}
    result = score([row], cases, reviews(cases, row, "match", "out_of_scope"))
    assert result["space_accuracy"] == 1
    assert result["scope_violations"] == 1 and result["passed"] == 0
    assert result["failures"] == {"M45#1": ["out_of_scope"]}


def split_pair():
    cases, row = sample()
    row["turn"]["final"] = {"x": {**output(cases), "content": "part a"}, "y": {**output(cases), "content": "part b"}}
    return cases, row


def test_complete_split_covers_the_target_without_hurting_precision():
    cases, row = split_pair()
    result = score([row], cases, reviews(cases, row, "split:1@1/2", "split:1@2/2"))
    assert result["passed"] == 1 and result["missed"] == 0
    assert result["split_facts"] == 2 and result["precision"] == 1.0 and result["valid_facts"] == 1


def test_incomplete_or_redundant_split_does_not_pass():
    cases, row = split_pair()
    del row["turn"]["final"]["y"]
    result = score([row], cases, reviews(cases, row, "split:1@1/2"))
    assert result["missed"] == 1 and result["partial_facts"] == 1 and result["split_facts"] == 0
    assert result["failures"] == {"M45#1": ["miss", "split:1"]}
    cases, row = split_pair()
    result = score([row], cases, reviews(cases, row, "split:1@1/2", "match"))
    assert result["duplicates"] == 1 and result["passed"] == 0 and result["missed"] == 0


def test_split_part_keeps_metadata_checks():
    cases, row = split_pair()
    row["turn"]["final"]["y"]["space_id"] = "global"
    result = score([row], cases, reviews(cases, row, "split:1@1/2", "split:1@2/2"))
    assert result["passed"] == 0 and result["valid_facts"] == 0 and result["space_accuracy"] == 0.0


@pytest.mark.parametrize("labels", [("split:1@3/2", "split:1@1/2"), ("split:1@1/1", "match"),
                                    ("split:2@1/2", "split:2@2/2"), ("split:1@1/2", "split:1@2/3")])
def test_invalid_or_inconsistent_split_is_rejected(labels):
    cases, row = split_pair()
    with pytest.raises(ValueError):
        score([row], cases, reviews(cases, row, *labels))
