"""Restatements and corrections must stay distinct across writes and consolidation."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from wright.domain.model.memory import GLOBAL_SPACE_ID

from .helpers import Clock, make_service, write


def _preference(service, content, **kwargs):
    return write(service, content, kind="preference", subject="user", space=GLOBAL_SPACE_ID, **kwargs)


@pytest.mark.parametrize(("original", "restated"), [
    ("用户默认希望用中文交流。", "我的默认交流语言是中文。"),
    ("用户的默认交流语言是中文。", "请默认用中文回复。"),
    ("用户喜欢先看示例再看原理。", "别忘了我喜欢先看示例再看原理。"),
    ("I prefer replies in English.", "Reply in English by default."),
])
def test_reworded_restatement_is_left_to_the_model(tmp_path, original, restated):
    service = make_service(tmp_path)
    prior = _preference(service, original, markers=("PrivateMarker",)).fact
    generation = service.generation
    result = _preference(service, restated, actor="agent", user_texts=(restated,), markers=("ProjectZephyr",))
    assert result.status == "needs_decision" and prior in result.related
    answer = _preference(service, restated, actor="agent", user_texts=(restated,), duplicate_of=prior.id,
                         markers=("ProjectZephyr",))
    assert answer.status == "duplicate" and answer.fact.id == prior.id
    # Nothing new was written, and the original keeps its own protections.
    assert service.list_facts(statuses=None) == [service.get_fact(prior.id)]
    assert "PrivateMarker" in service.get_fact(prior.id).markers
    assert service.generation >= generation


def test_identical_text_is_one_fact_whatever_reason_or_kind(tmp_path):
    service = make_service(tmp_path)
    prior = write(service, "部署目标是 deploy.example.com。", kind="fact", why="seed").fact
    result = write(service, "部署目标是 deploy.example.com", kind="constraint", why="用户重申",
                   actor="agent", user_texts=("部署目标还是 deploy.example.com",), markers=("deploy-box",))
    assert result.status == "duplicate" and result.fact.id == prior.id
    assert "deploy-box" in service.get_fact(prior.id).markers
    assert len(service.list_facts()) == 1


@pytest.mark.parametrize(("first", "second"), [
    ("Copy files from staging to production.", "Copy files from production to staging."),
    ("Always deploy the current release to the staging server before running integration tests.",
     "Always deploy the current release to the staging server before running integration tests twice."),
    ("Do use this option in the production environment when deploying the latest stable release.",
     "Do not use this option in the production environment when deploying the latest stable release."),
    ("Use port 8080 when running the local development server for this project on macOS.",
     "Use port 8000 when running the local development server for this project on macOS."),
    ("Node 18.0", "Node 180"),
    ("Use C++", "Use C"),
    ("Use -X", "Use -x"),
    ("Build /Repo/Test", "Build /repo/test"),
    ("foo bar", "foobar"),
])
def test_similar_or_punctuation_sensitive_facts_survive_both_paths(tmp_path, first, second):
    service = make_service(tmp_path)
    prior = write(service, first).fact
    result = write(service, second)
    assert result.status == "created"
    assert service.consolidate() == []
    assert {f.id for f in service.list_facts()} == {prior.id, result.fact.id}


def test_word_overlap_only_suggests_related_records(tmp_path):
    service = make_service(tmp_path)
    prior = write(service, "Copy files from staging to production.").fact
    result = write(service, "Copy files from production to staging.")
    assert result.related == (prior,)


@pytest.mark.parametrize("change", [
    {"kind": "constraint"}, {"subject": "project"}, {"why": "Only for release builds"}, {"markers": ("PrivateMarker",)},
])
def test_matching_text_in_one_space_is_a_duplicate(tmp_path, change):
    service = make_service(tmp_path)
    prior = write(service, "Use the release branch").fact
    assert write(service, prior.content, **change).status == "duplicate"
    assert len(service.list_facts()) == 1
    assert set(change.get("markers", ())) <= set(service.get_fact(prior.id).markers)


def test_matching_text_in_another_space_is_kept(tmp_path):
    service = make_service(tmp_path)
    write(service, "Use the release branch")
    assert write(service, "Use the release branch", space=GLOBAL_SPACE_ID).status == "created"
    assert service.consolidate() == []
    assert len(service.list_facts()) == 2


def test_conditions_and_language_changes_are_not_restatements(tmp_path):
    service = make_service(tmp_path)
    prior = _preference(service, "用户默认希望用中文交流。").fact
    for content in ("仅在讨论项目时默认用中文交流。", "不要默认用中文交流。", "默认用繁体中文交流。"):
        assert _preference(service, content).status == "created"
    result = _preference(service, "默认用英文回复。", supersedes=prior.id)
    assert result.superseded == prior.id
    assert service.consolidate() == []
    assert len(service.list_facts()) == 4


def test_consolidation_prefers_pinned_restatement_and_preserves_history(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    prior = _preference(service, "用户默认希望用中文交流。").fact
    clock.advance(seconds=1)
    pinned = _preference(service, "用户默认希望用中文交流。", force_new=True, pin=True).fact
    assert [c.action for c in service.consolidate()] == ["merge"]
    assert service.list_facts() == [pinned]
    assert service.get_fact(prior.id).superseded_by == pinned.id
    assert service.resident_generation == service.generation
    assert service.consolidate() == []


def test_consolidation_respects_origin_and_evidence(tmp_path):
    service = make_service(tmp_path)
    inferred = write(service, "Use uv", actor="extractor", sources=("ep-first",)).fact
    assert write(service, inferred.content, actor="user").status == "created"
    write(service, inferred.content, actor="extractor", sources=("ep-second",), force_new=True)
    assert service.consolidate() == []
    assert len(service.list_facts()) == 3


def test_two_connections_cannot_both_create_the_same_preference(tmp_path):
    services = [make_service(tmp_path) for _ in range(2)]
    ready = Barrier(2)

    def save(service):
        ready.wait(timeout=5)
        return _preference(service, "我喜欢先看示例再看原理。").status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, services)) == ["created", "duplicate"]
    assert len(services[0].list_facts()) == 1


def test_condition_given_only_as_a_reason_is_pointed_back_to_content(tmp_path):
    service = make_service(tmp_path)
    content = "默认用英文回复。"
    _preference(service, content, actor="agent", user_texts=(content,))
    reason = "只在练习英语时"
    second = _preference(service, content, actor="agent", user_texts=(reason + "，" + content,), why=reason)
    assert second.status == "duplicate" and "condition" in second.message


def test_plain_language_name_is_not_necessarily_a_reply_default(tmp_path):
    service = make_service(tmp_path)
    _preference(service, "用户默认希望用中文交流。")
    assert _preference(service, "我默认用中文").status == "created"
    assert service.consolidate() == []


def test_quarantined_preference_cannot_be_activated_by_duplicate_detection(tmp_path):
    service = make_service(tmp_path)
    content = "我喜欢先看示例再看原理。"
    pending = _preference(service, content, actor="agent", external_texts=(content,))
    assert pending.status == "quarantined"
    result = _preference(service, content, actor="agent", user_texts=(content,))
    assert result.status == "duplicate" and result.fact == pending.fact
    assert not service.list_facts()


def test_consolidation_does_not_cross_sharing_boundaries(tmp_path):
    service = make_service(tmp_path)
    original = _preference(service, "默认用中文回复。").fact
    copy = _preference(service, original.content, force_new=True).fact
    service.update_fact(copy.id, actor="user", shareable=True)
    assert service.consolidate() == []
    assert len(service.list_facts()) == 2
