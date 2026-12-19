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
def test_preference_restatement_preserves_original_even_with_replacement_id(tmp_path, original, restated):
    service = make_service(tmp_path)
    prior = _preference(service, original).fact
    generation = service.generation
    for target in ("", prior.id):
        result = _preference(service, restated, actor="agent", user_texts=(restated,), supersedes=target)
        assert result.status == "duplicate"
        assert result.fact == prior and not result.superseded
    assert service.generation == generation
    assert service.list_facts(statuses=None) == [prior]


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
    {"kind": "constraint"}, {"subject": "project"}, {"space": GLOBAL_SPACE_ID},
    {"why": "Only for release builds"}, {"markers": ("PrivateMarker",)},
])
def test_matching_text_cannot_erase_different_context(tmp_path, change):
    service = make_service(tmp_path)
    prior = write(service, "Use the release branch").fact
    assert write(service, prior.content, **change).status == "created"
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
    pinned = _preference(service, "我的默认交流语言是中文。", force_new=True, pin=True).fact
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


def test_user_supplied_reason_distinguishes_global_preferences(tmp_path):
    service = make_service(tmp_path)
    content = "默认用英文回复。"
    first = _preference(service, content, actor="agent", user_texts=(content,), why="用户的全局语言偏好")
    assert first.fact.why == ""
    reason = "只在练习英语时"
    second = _preference(service, content, actor="agent", user_texts=(reason + "，" + content,), why=reason)
    assert second.status == "created" and second.fact.why == reason
    assert service.consolidate() == []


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


def test_language_restatement_cannot_discard_distinctive_markers(tmp_path):
    service = make_service(tmp_path)
    prior = _preference(service, "用户默认希望用中文交流。", markers=("PrivateMarker",)).fact
    content = "我的默认交流语言是中文。"
    result = _preference(service, content, actor="agent", user_texts=(content,), markers=("ProjectZephyr",))
    assert result.status == "created"
    assert service.consolidate() == []
    assert service.get_fact(prior.id).markers == ("PrivateMarker",)
    assert service.get_fact(result.fact.id).markers == ("ProjectZephyr",)
