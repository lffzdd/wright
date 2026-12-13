from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.memory.helpers import Clock, ScriptedSelector, episode, make_service, write
from tests.memory.test_tools_and_manager import _setup
from wright.application.memory.recall import (
    build_resident,
    prepare_turn_context,
    project_resident,
    reproject_facts,
)
from wright.domain.model.memory import GLOBAL_SPACE_ID, repo_space_id

REPO = repo_space_id("proj-a")


def test_resident_block_has_pinned_index_and_due_commitments(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    pinned = write(service, "Always answer in Chinese.", space=GLOBAL_SPACE_ID, pin=True).fact
    indexed = write(service, "Run docker compose up db before pytest.", kind="constraint").fact
    archived = write(service, "CI might be flaky on Mondays.", actor="agent").fact
    service.create_commitment("Remind the user to renew the passport", space_id=GLOBAL_SPACE_ID, due="2026-11-03")
    service.create_commitment("Far away", space_id=GLOBAL_SPACE_ID, due="2027-06-01")
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO, now=clock())
    assert view.text.startswith("<MEMORY_CONTEXT>")
    assert f"[{pinned.id}]" in view.text and "Always answer in Chinese." in view.text
    assert f"[{indexed.id}]" in view.text
    assert archived.id not in view.text
    assert "1 more facts are reachable" in view.text
    assert "renew the passport" in view.text
    assert "Far away" not in view.text


def test_resident_block_only_reads_readable_spaces(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    service.ensure_repo_space("proj-b")
    write(service, "Project B uses Gradle.", space=repo_space_id("proj-b"))
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO, now=clock())
    assert "Gradle" not in view.text


def test_pinned_overflow_falls_back_to_the_index(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    long_text = "Detail " * 200
    first = write(service, "First pinned: " + long_text, space=GLOBAL_SPACE_ID, pin=True).fact
    second = write(service, "Second pinned: " + long_text, space=GLOBAL_SPACE_ID, pin=True, force_new=True).fact
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID], current_space=GLOBAL_SPACE_ID, now=clock(), pinned_budget=500)
    assert view.pinned_ids == (first.id,)
    assert second.id in view.indexed_ids


def test_project_resident_replaces_any_earlier_prefix():
    once = project_resident("SYSTEM", "<MEMORY_CONTEXT>\nA\n</MEMORY_CONTEXT>")
    twice = project_resident(once, "<MEMORY_CONTEXT>\nB\n</MEMORY_CONTEXT>")
    assert twice == "SYSTEM\n\n<MEMORY_CONTEXT>\nB\n</MEMORY_CONTEXT>\n"
    # A block stored at the front by an older version moves to the end.
    legacy = project_resident("<MEMORY_CONTEXT>\nA\n</MEMORY_CONTEXT>\n\nSYSTEM", "<MEMORY_CONTEXT>\nB\n</MEMORY_CONTEXT>")
    assert legacy == twice
    legacy = project_resident("<CORE_MEMORY>\nold\n</CORE_MEMORY>\n\nSYSTEM", "")
    assert legacy == "SYSTEM"


def test_turn_context_injects_only_what_the_selector_picked(tmp_path):
    selector = ScriptedSelector()
    service = make_service(tmp_path, selector=selector)
    chosen = write(service, "Orders API pagination uses cursors.", kind="constraint").fact
    write(service, "Unrelated note about the logo color.")
    service.save_episode(episode("ep-past", goal="add pagination to orders API", session_id="old"))
    service.save_episode(episode("ep-same", goal="pagination in this very session", session_id="now"))
    selector.facts = (chosen.id, "f-0000000000000bad")
    selector.episodes = ("ep-past", "ep-same")
    context = prepare_turn_context(
        service, "add pagination to the orders API", space_ids=[GLOBAL_SPACE_ID, REPO],
        project_id="proj-a", session_id="now",
    )
    assert "ep-same" not in selector.calls[0]["episodes"]
    assert context.selected_fact_ids == (chosen.id,)
    assert "Orders API pagination uses cursors." in context.fact_text
    assert "logo color" not in context.fact_text
    assert context.rendered_episode_ids == ("ep-past",)
    assert service.get_fact(chosen.id).use_count == 1


def test_selector_failure_injects_nothing(tmp_path):
    service = make_service(tmp_path, selector=ScriptedSelector(failed=True))
    write(service, "Orders API pagination uses cursors.")
    context = prepare_turn_context(service, "pagination", space_ids=[REPO], project_id="proj-a")
    assert context.selector_failed
    assert context.fact_text == "" and context.episode_text == ""


def test_reproject_drops_a_fact_forgotten_mid_turn(tmp_path):
    selector = ScriptedSelector()
    service = make_service(tmp_path, selector=selector)
    fact = write(service, "Orders API pagination uses cursors.").fact
    selector.facts = (fact.id,)
    context = prepare_turn_context(service, "pagination", space_ids=[REPO], project_id="proj-a")
    service.forget(fact.id)
    assert reproject_facts(service, context).fact_text == ""


def test_pinned_preference_is_labeled_with_scope_and_kind(tmp_path):
    service = make_service(tmp_path)
    fact = write(service, "Keep explanations brief.", kind="preference", space=GLOBAL_SPACE_ID, pin=True).fact
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO, now=service.clock())
    assert f"[{fact.id}] (global, preference)" in view.text


@pytest.mark.parametrize("task", [
    "", "hi", "谢谢！", "好", "可以", "好的，继续。", "好的继续", "下一步", "请继续", "好，跑一下测试", "跑下测试",
    "运行测试", "OK, go ahead!", "Sure!", "Continue.", "Please run the tests.", "run tests", "Next step",
])
def test_routine_turn_skips_selection_even_with_candidates(tmp_path, task):
    selector = ScriptedSelector(episodes=("ep-test",))
    service = make_service(tmp_path, selector=selector)
    fact = write(service, "Check the database before running tests.").fact
    selector.facts = (fact.id,)
    service.save_episode(episode("ep-test", goal="run the tests"))
    context = prepare_turn_context(service, task, space_ids=[REPO], project_id="proj-a")
    assert not selector.calls
    assert not context.selector_attempted and not context.selector_failed
    assert not context.fact_text and not context.episode_text
    assert context.space_ids == (REPO,) and context.project_id == "proj-a"
    assert context.generation == service.generation
    assert service.get_fact(fact.id).use_count == 0


@pytest.mark.parametrize("task", [
    "测试", "出差安排", "我的偏好？", "上次怎么跑测试？", "继续上次的部署", "按之前的约定跑测试",
    "跑一下测试，然后发版", "好的，继续，别忘了之前的要求", "跑一下测试？", "Run the orders tests",
    "Continue from last time", "Run tests as usual", "Next steps for travel?",
])
def test_specific_or_contextual_task_still_selects_memory(tmp_path, task):
    selector = ScriptedSelector()
    service = make_service(tmp_path, selector=selector)
    fact = write(service, "Check the database before running tests.").fact
    selector.facts = (fact.id,)
    context = prepare_turn_context(service, task, space_ids=[REPO], project_id="proj-a", include_recent=False)
    assert context.selected_fact_ids == (fact.id,)
    assert [call["task"] for call in selector.calls] == [task]


def test_skipped_turn_avoids_candidate_reads_and_does_not_suppress_the_next_turn(tmp_path, monkeypatch):
    manager, _ = _setup(tmp_path)
    service = manager.service
    pinned = write(service, "Answer in Chinese.", space=GLOBAL_SPACE_ID, pin=True).fact
    rule = write(service, "Check the database first.", space=manager.repo_space_id).fact
    selector = ScriptedSelector(facts=(rule.id,))
    service.selector = selector
    session = SimpleNamespace(
        workspace_dir=tmp_path / "proj", agent_root_turn_id="first", current_goal=lambda: "跑一下测试",
    )
    with monkeypatch.context() as patch:
        reads = Mock()
        for name in ("list_facts", "list_episodes", "list_commitments"):
            patch.setattr(service, name, getattr(reads, name))
        first = manager.recall_for_turn(session)
        assert manager.recall_for_turn(session) is first
        assert not reads.mock_calls
    assert not selector.calls
    [call] = manager.meter.selections
    assert (call.status, call.attempts, call.reason_codes) == ("skipped", 0, ("routine_turn",))
    resident = manager.resident_block()
    assert pinned.content in resident and rule.content in resident
    write(service, "Another fact.", space=manager.repo_space_id)
    refreshed = manager.recall_for_turn(session)
    assert refreshed.generation == service.generation and not refreshed.selector_attempted
    assert refreshed.selector_skip_reason == "routine_turn"
    assert not selector.calls and len(manager.meter.selections) == 1
    session.agent_root_turn_id = "second"
    session.current_goal = lambda: "上次怎么跑测试？"
    assert manager.recall_for_turn(session).selected_fact_ids == (rule.id,)
    assert len(selector.calls) == 1
    assert pinned.id not in selector.calls[0]["facts"]
