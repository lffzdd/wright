"""Recall old, differently worded memories without bypassing the selector."""

import json
from types import SimpleNamespace

import pytest

from tests.memory.helpers import Clock, episode, write
from tests.memory.test_tools_and_manager import _setup
from wright.application.memory.recall import prepare_turn_context
from wright.domain.model.llm.events import ContentDone, UsageEvent
from wright.infrastructure.llm.context_selector import LlmContextSelector


@pytest.fixture
def archive(tmp_path):
    manager, _ = _setup(tmp_path)
    service = manager.service
    service.clock = clock = Clock()
    target = write(
        service,
        "下周去上海的机票和酒店已订好。",
        space=manager.repo_space_id,
        actor="extractor",
    ).fact
    for i in range(12):
        clock.advance(minutes=1)
        write(service, f"Logo variant {i}", space=manager.repo_space_id, force_new=True)
    return manager, target


def _answers(manager, *answers):
    requests = []

    def model(messages, **kwargs):
        index = len(requests)
        requests.append(messages[1]["content"])
        yield UsageEvent({"prompt_tokens": 10, "completion_tokens": 5})
        reply = answers[index]
        yield ContentDone(reply if isinstance(reply, str) else json.dumps(reply))

    manager.selector_llm = model
    return requests


def test_semantic_fallback_requires_new_candidates_and_rechecks_ids(archive):
    manager, target = archive
    service = manager.service
    other = service.ensure_repo_space("other")
    private = service.ensure_personal_space("私人")
    for space in (other, private):
        write(service, "酒店机票 private", space=space.id)
    excluded = write(service, "酒店 excluded", space=manager.repo_space_id).fact
    pinned = write(service, "酒店 pinned", space=manager.repo_space_id, pin=True).fact
    current = episode(
        "ep-current", project=manager.current_project_id, goal="酒店", session_id="now"
    )
    service.save_episode(current)
    service.save_episode(
        episode(
            "ep-old",
            project=manager.current_project_id,
            goal="预订酒店",
            session_id="then",
        )
    )
    requests = _answers(
        manager,
        {"selected_facts": [target.id], "search_terms": ["机票", "酒店"]},
        {
            "selected_facts": [pinned.id, "f-1", "f-1", excluded.id],
            "selected_episodes": ["ep-old", "ep-current"],
        },
    )
    result = prepare_turn_context(
        service,
        "出差安排",
        space_ids=manager.readable_space_ids,
        project_id=manager.current_project_id,
        include_recent=False,
        session_id="now",
        exclude_fact_ids=[excluded.id],
    )
    assert target.content not in requests[0]
    assert len(requests) == 2 and target.content in requests[1] and "出差安排" in requests[1]
    assert "Logo" not in requests[1]
    for marker in ("private", "excluded", "pinned", "ep-current"):
        assert all(marker not in request for request in requests)
    assert result.selected_fact_ids == (target.id,)
    assert result.rendered_episode_ids == ("ep-old",)
    assert service.get_fact(target.id).use_count == 1


def test_both_selector_calls_are_metered_and_cached(archive, tmp_path):
    manager, target = archive
    requests = _answers(
        manager,
        {"search_terms": ["酒店"]},
        {"selected_facts": ["f-1"], "search_terms": ["more"]},
    )
    session = SimpleNamespace(
        workspace_dir=tmp_path / "proj",
        agent_root_turn_id="t1",
        current_goal=lambda: "出差安排",
    )
    first = manager.recall_for_turn(session)
    assert manager.recall_for_turn(session) is first
    assert target.content in first.fact_text and len(requests) == 2
    [observation] = manager.meter.selections
    assert (observation.attempts, observation.total_tokens) == (2, 30)


@pytest.mark.parametrize(
    "terms", [["不存在"], ["出差安排"], ["机"], ["a" * 100], [None, 7], "机票"]
)
def test_empty_or_invalid_expansion_never_retries(archive, terms):
    manager, target = archive
    requests = _answers(manager, {"search_terms": terms})
    context = manager._prepare_context(
        "出差安排", project_id=manager.current_project_id
    )
    assert len(requests) == 1 and not context.fact_text
    assert manager.service.get_fact(target.id).use_count == 0


def test_first_pass_pick_survives_second_pass_failure(archive):
    manager, target = archive
    preference = write(manager.service, "出差住宿标准每晚不超过 600 元", space="global").fact
    requests = _answers(
        manager,
        {"selected_facts": ["f-1"], "search_terms": ["酒店"]},
        "bad json",
    )
    result = manager._prepare_context("出差安排", project_id=manager.current_project_id)
    assert len(requests) == 2
    assert (
        result.selected_fact_ids == (preference.id,)
        and target.content not in result.fact_text
    )
    assert manager.service.get_fact(target.id).use_count == 0


def test_no_repeat_for_a_direct_hit_or_routine_turn(archive):
    manager, target = archive
    requests = _answers(manager, {"selected_facts": ["f-1"]})
    manager._prepare_context("继续", project_id=manager.current_project_id)
    assert requests == []
    result = manager._prepare_context("机票", project_id=manager.current_project_id)
    assert result.selected_fact_ids == (target.id,) and len(requests) == 1


def test_episode_only_followup_can_recall_an_english_plural(tmp_path):
    manager, _ = _setup(tmp_path)
    manager.service.save_episode(
        episode(
            "ep-backup",
            project=manager.current_project_id,
            goal="Nightly database backups",
            session_id="prev",
        )
    )
    # No candidate means no selector call, even when old episodes exist.
    empty = _answers(manager)
    manager._prepare_context(
        "How do we prevent data loss?",
        project_id=manager.current_project_id,
        include_recent=False,
    )
    assert empty == []
    manager.service.save_episode(
        episode(
            "ep-data",
            project=manager.current_project_id,
            goal="Data dashboard colors",
            session_id="then",
        )
    )
    requests = _answers(
        manager, {"search_terms": ["backup"]}, {"selected_episodes": ["ep-backup"]}
    )
    result = manager._prepare_context(
        "How do we prevent data loss?",
        project_id=manager.current_project_id,
        include_recent=False,
    )
    assert (
        len(requests) == 2
        and "ep-data" in requests[0]
        and "ep-backup" not in requests[0]
    )
    assert result.rendered_episode_ids == ("ep-backup",)


def test_second_pass_cannot_resurrect_first_pass_ids_or_inject_suggestions(archive):
    manager, target = archive
    first = write(manager.service, "Logo only", space=manager.repo_space_id).fact
    requests = _answers(
        manager,
        {"search_terms": ["酒店", "synthetic_suggestion"]},
        {"selected_facts": [first.id], "search_terms": ["Logo"]},
    )
    result = manager._prepare_context("出差安排", project_id=manager.current_project_id)
    assert (
        len(requests) == 2 and first.content in requests[0] and first.content not in requests[1]
    )
    assert "synthetic_suggestion" not in requests[1]
    assert not result.fact_text and not result.selected_fact_ids
    assert manager.service.get_fact(target.id).use_count == 0


def test_terms_after_a_hit_search_the_rest_and_keep_the_hit(archive):
    # A codename hit can still need the fact it points to: the selector asks.
    manager, target = archive
    direct = write(
        manager.service, "出差安排已经取消", space=manager.repo_space_id
    ).fact
    manager.service.save_episode(
        episode("ep-trip", project=manager.current_project_id, goal="出差安排", session_id="then")
    )
    requests = _answers(
        manager,
        {"selected_facts": ["f-1"], "selected_episodes": ["ep-trip"], "search_terms": ["酒店"]},
        {"selected_facts": ["f-1"]},
    )
    result = manager._prepare_context("出差安排", project_id=manager.current_project_id)
    assert len(requests) == 2 and target.content not in requests[0] and target.content in requests[1]
    # The second look sees what was already chosen, as context it cannot pick again.
    assert direct.id not in requests[1] and "Already selected" in requests[1] and direct.content in requests[1]
    assert result.selected_fact_ids == (direct.id, target.id)
    assert result.rendered_episode_ids == ("ep-trip",)


def test_a_hit_without_terms_needs_one_call(archive):
    manager, _ = archive
    direct = write(
        manager.service, "出差安排已经取消", space=manager.repo_space_id
    ).fact
    requests = _answers(manager, {"selected_facts": ["f-1"]})
    result = manager._prepare_context("出差安排", project_id=manager.current_project_id)
    assert result.selected_fact_ids == (direct.id,) and len(requests) == 1


def test_failed_confirmation_without_usage_does_not_hide_cost_or_touch_target(archive):
    manager, target = archive
    seen = []
    manager.usage_observer = seen.append

    def model(messages, **kwargs):
        if target.content in messages[1]["content"]:
            raise TimeoutError
        yield UsageEvent({"prompt_tokens": 10, "completion_tokens": 5})
        yield ContentDone('{"search_terms":["酒店"]}')

    manager.selector_llm = model
    context = manager._prepare_context(
        "出差安排", project_id=manager.current_project_id
    )
    assert context.selector_failed and not context.fact_text
    assert manager.service.get_fact(target.id).use_count == 0
    [observation] = manager.meter.selections
    assert observation.attempts == 2 and observation.reason_codes == ("TimeoutError",)
    assert observation.total_tokens is None and not observation.usage_available
    assert [item.total_tokens for item in seen] == [15]


def test_selector_only_requests_terms_when_records_remain(tmp_path):
    manager, tools = _setup(tmp_path)
    assert not manager._prepare_context(
        "出差安排", project_id=manager.current_project_id
    ).selector_attempted
    write(manager.service, "酒店", space=manager.repo_space_id)
    prompts = []

    def model(messages, **kwargs):
        prompts.append(messages[0]["content"])
        yield ContentDone('{"search_terms":["酒店"]}')

    manager.selector_llm = model
    manager._prepare_context("出差安排", project_id=manager.current_project_id)
    tools["memory_search"].call({"query": "出差安排"}, None)
    assert len(prompts) == 1 and "search_terms" not in prompts[0]


def test_expansion_asks_for_terms_in_the_records_language():
    from wright.infrastructure.llm.context_selector import _EXPANSION_PROMPT

    assert "language the candidate\nrecords use" in _EXPANSION_PROMPT


def test_selector_knows_which_project_the_facts_belong_to(archive):
    manager, _ = archive
    requests = _answers(manager, {"search_terms": ["酒店"]}, {})
    manager._prepare_context("Which port does alpha use?", project_id=manager.current_project_id)
    first, follow_up = requests
    assert manager.repo_space_id not in first and "| this project |" in first
    assert f"`{manager._project_root.name}`" in first
    # A follow-up list says how it was found and that choosing none is normal.
    assert "keyword search" in follow_up and "none" in follow_up
    assert "keyword search" not in first


def test_forget_during_expansion_discards_the_first_episode_too(archive):
    manager, target = archive
    service = manager.service
    prior = episode("ep-journey", project=manager.current_project_id, goal="出差安排")
    service.save_episode(prior)
    calls = []

    def model(messages, **kwargs):
        calls.append(messages)
        if len(calls) == 1:
            yield ContentDone(json.dumps({"selected_episodes": [prior.id], "search_terms": ["酒店"]}))
        else:
            service.forget(prior.id)
            yield ContentDone('{"selected_facts": []}')

    manager.selector_llm = model
    result = manager._prepare_context("出差安排", project_id=manager.current_project_id)
    assert len(calls) == 2 and not result.selector_failed
    assert not result.episode_text and not result.selected_episode_ids and not result.episodes
    assert service.get_fact(target.id).use_count == 0


def test_fact_labels_are_request_local_and_do_not_rewrite_content(archive):
    manager, target = archive
    other = write(manager.service, f"酒店的旧编号是 {target.id}", space=manager.repo_space_id).fact
    requests = _answers(manager, {"selected_facts": ["f-1", "f-999", target.id]})
    result = manager._prepare_context("酒店的旧编号是什么", project_id=manager.current_project_id)
    assert result.selected_fact_ids == (other.id,)
    assert other.content in requests[0] and other.id not in requests[0]
    assert other.id in result.fact_text and "f-1 |" not in result.fact_text


@pytest.mark.parametrize("task,manifest,expand,translated", [
    ("Plan a trip", "历史任务", True, True),
    ("安排出行", "历史任务", True, False),
    ("Plan a trip", "history", True, False),
    ("Plan a trip", "历史任务", False, False),
])
def test_translation_uses_only_existing_first_pass_budget(task, manifest, expand, translated):
    calls = []

    def model(messages, **kwargs):
        calls.append(messages[0]["content"])
        yield ContentDone(json.dumps({
            "translated_terms": [3, "English", "出行", "交通", "旅行", "计划"],
            "search_terms": ["travel", "trip", "plan", "tour"],
        }))

    result = LlmContextSelector(model).select(
        task=task, fact_manifest=manifest, episode_manifest="", allow_expansion=expand,
    )
    assert len(calls) == 1
    assert ("translated_terms" in calls[0]) == translated
    expected = ("出行", "交通", "旅行", "travel", "trip", "plan") if translated else (
        "travel", "trip", "plan", "tour",
    )
    assert result.search_terms == (expected if expand else ())
