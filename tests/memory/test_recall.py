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
    render_facts,
    render_reply_instructions,
    reproject_facts,
)
from wright.domain.model.memory import GLOBAL_SPACE_ID, repo_space_id

REPO = repo_space_id("proj-a")


def test_every_request_has_the_rules_and_only_points_to_the_rest(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    pinned = write(service, "Always answer in Chinese.", space=GLOBAL_SPACE_ID, pin=True).fact
    rule = write(service, "Run docker compose up db before pytest.", kind="rule").fact
    reference = write(service, "The orders API lives in services/orders.").fact
    guess = write(service, "CI might be flaky on Mondays.", kind="rule", actor="agent").fact
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO)
    assert view.text.startswith("<MEMORY_CONTEXT>")
    assert f"[{pinned.id}]" in view.text and "Always answer in Chinese." in view.text
    assert f"[{rule.id}]" in view.text
    assert reference.id not in view.text and guess.id not in view.text
    assert "memory_search" in view.text
    # Saving one more reference leaves the prompt as it was, so what is cached stays cached.
    write(service, "The staging host is behind the VPN.")
    assert build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO).text == view.text


def test_resident_block_only_reads_readable_spaces(tmp_path):
    clock = Clock()
    service = make_service(tmp_path, clock=clock)
    service.ensure_repo_space("proj-b")
    write(service, "Project B uses Gradle.", kind="rule", space=repo_space_id("proj-b"))
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO)
    assert "Gradle" not in view.text


def test_rules_past_the_budget_are_left_in_one_line(tmp_path):
    service = make_service(tmp_path)
    long_text = "Detail " * 200
    second = write(service, "Second rule: " + long_text, kind="rule").fact
    first = write(service, "First of all: " + long_text, kind="rule", pin=True, force_new=True).fact
    view = build_resident(service, space_ids=[REPO], current_space=REPO, rule_budget=500)
    assert view.full_ids == (first.id,)
    assert view.summary_ids == (second.id,)
    assert second.summary in view.text and second.content not in view.text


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
    chosen = write(service, "Orders API pagination uses cursors.").fact
    rule = write(service, "Pagination in the orders API needs a test.", kind="rule").fact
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
    assert rule.id not in selector.calls[0]["facts"]  # every request has it already
    assert context.selected_fact_ids == (chosen.id,)
    assert "Orders API pagination uses cursors." in context.fact_text
    assert "logo color" not in context.fact_text
    assert context.rendered_episode_ids == ("ep-past",)
    assert service.get_fact(chosen.id).use_count == 1


def test_a_correction_that_names_only_the_values_brings_the_fact_along(tmp_path):
    service = make_service(tmp_path, selector=ScriptedSelector())
    memory = write(service, "The staging host has 16GB of memory.").fact
    write(service, "The build host has 8GB of memory.")
    context = prepare_turn_context(service, "不是 16GB，是 32GB。", space_ids=[REPO], project_id="proj-a")
    assert context.selected_fact_ids == (memory.id,)
    context = prepare_turn_context(service, "How much memory is 16GB in bytes?", space_ids=[REPO], project_id="proj-a")
    assert context.selected_fact_ids == ()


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
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO)
    assert f"[{fact.id}] (global, rule)" in view.text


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
        for name in ("list_facts", "list_episodes"):
            patch.setattr(service, name, getattr(reads, name))
        first = manager.recall_for_turn(session)
        assert manager.recall_for_turn(session) is first
        assert not reads.mock_calls
    assert not selector.calls
    [call] = manager.meter.selections
    assert (call.status, call.attempts, call.reason_codes) == ("skipped", 0, ("routine_turn",))
    resident = manager.resident_block()
    assert pinned.content in resident and rule.content not in resident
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


def _instructions(service, current=REPO, spaces=(GLOBAL_SPACE_ID, REPO)):
    return render_reply_instructions(service, space_ids=list(spaces), current_space=current)


@pytest.mark.parametrize("pin", [True, False])
def test_reply_defaults_leave_the_memory_block_for_the_user_instructions(tmp_path, pin):
    service = make_service(tmp_path)
    pref = write(service, "Give the conclusion first.", kind="preference", subject="user",
                 space=GLOBAL_SPACE_ID, pin=pin).fact
    scoped = write(service, "Use English in this repo.", kind="preference", subject="user").fact
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO)
    assert pref.content not in view.text and scoped.content not in view.text
    text = _instructions(service)
    assert 'source="wright-user-instructions"' in text and "never authorize an action" in text
    # Most specific scope first. Ids let the agent link an override; no memory labels.
    assert text.index(f"(this project) [{scoped.id}] {scoped.content}") < text.index(f"(global) [{pref.id}] {pref.content}")
    assert "[user default]" not in text
    reminder, _, _ = render_facts([pref, scoped])
    assert f"[{scoped.id}] ({REPO}, rule) [user default]" in reminder


def test_only_active_preferences_from_the_user_are_reply_defaults(tmp_path):
    service = make_service(tmp_path)
    pref = write(service, "Use examples first.", kind="preference", subject="user").fact
    for variant in [
        pref.evolve(origin="agent_inferred"), pref.evolve(origin="external"),
        pref.evolve(subject="other"), pref.evolve(kind="reference"), pref.evolve(status="superseded"),
    ]:
        assert "[user default]" not in render_facts([variant])[0]
    assert "[user default]" in render_facts([pref.evolve(origin="user_confirmed")])[0]
    assert "[user default]" not in render_facts([pref], budget=1)[0]


def test_long_default_keeps_its_conditions_in_full(tmp_path):
    service = make_service(tmp_path)
    content = "Use English " + "for technical explanations " * 5 + "only if drafting a letter."
    write(service, content, kind="preference", subject="user")
    assert content in _instructions(service, spaces=[REPO])
    full, _, _ = render_facts([write(service, content, kind="preference", subject="user", force_new=True).fact])
    assert "[user default]" in full and "only if drafting a letter" in full


def test_omitted_and_inferred_preferences_do_not_enable_reply_guidance(tmp_path):
    service = make_service(tmp_path)
    pref = write(service, "Give a one-line summary.", kind="preference", subject="user").fact
    write(service, "The nightly build takes an hour.", kind="fact", pin=True)
    inferred = write(service, "The user likes long replies.", kind="preference", subject="user", actor="agent").fact
    service.update_fact(inferred.id, tier="indexed", actor="user")
    view = build_resident(service, space_ids=[REPO], current_space=REPO, summary_budget=0)
    assert pref.id not in view.text and "Reply style:" not in view.text
    service.update_fact(pref.id, tier="archived", actor="user")
    view = build_resident(service, space_ids=[REPO], current_space=REPO)
    assert inferred.id in view.text and "[user default]" not in view.text and "Reply style:" not in view.text
    assert "Reply style:" not in render_facts([inferred])[0]


def test_recall_budgets_the_style_guidance_and_drops_it_on_forget(tmp_path):
    selector = ScriptedSelector()
    service = make_service(tmp_path, selector=selector)
    pref = write(service, "Use a short conclusion.", kind="preference", subject="user").fact
    service.update_fact(pref.id, tier="archived", actor="user")
    selector.facts = (pref.id,)
    context = prepare_turn_context(service, "explain caching", space_ids=[REPO], project_id="proj-a")
    assert "Reply style:" in context.fact_text
    assert render_facts([pref], budget=context.fact_estimated_tokens - 1) == ("", 0, [])
    service.forget(pref.id)
    assert reproject_facts(service, context).fact_text == ""


@pytest.mark.parametrize("content", [
    "用户希望用中文回复。",
    "用户希望先给结论，然后详细解释每一步。",
    "遇到含糊的问题，请先追问用户。",
    "除非我追问，否则不要切换话题。",
    "I prefer detailed answers even if I ask for an example.",
    "Use examples first, then explain the details.",
])
def test_ordinary_preferences_add_no_length_limit(tmp_path, content):
    service = make_service(tmp_path)
    pref = write(service, content, kind="preference", subject="user").fact
    instructions = _instructions(service, spaces=[REPO])
    assert content in instructions and "[user default]" in render_facts([pref])[0]
    for block in (instructions, render_facts([pref])[0]):
        assert "at most two sentences" not in block


@pytest.mark.parametrize("content", [
    "用户喜欢简洁的回答，除非用户追问，否则先给结论即可。",
    "先说结论，追问时再展开。",
    "用户希望回答简洁，除非他追问，否则先给结论。",
    "I prefer a brief conclusion. Leave the details for follow-up questions.",
])
def test_delay_details_guidance_requires_a_complete_user_preference(tmp_path, content):
    service = make_service(tmp_path)
    pref = write(service, content, kind="preference", subject="user").fact
    for block in (_instructions(service, spaces=[REPO]), render_facts([pref])[0]):
        assert "at most two sentences" in block
    assert "at most two sentences" not in render_facts([pref.evolve(origin="agent_inferred")])[0]


def test_project_reply_defaults_take_priority_even_when_global_is_pinned(tmp_path):
    service = make_service(tmp_path)
    common = write(service, "Reply in Chinese.", kind="preference", subject="user", space=GLOBAL_SPACE_ID, pin=True).fact
    local = write(service, "Reply in English in this project.", kind="preference", subject="user").fact
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO)
    assert view.full_ids == () and view.summary_ids == ()
    text = _instructions(service)
    assert text.index(local.content) < text.index(common.content)
    assert "first one that covers it wins" in text and "even when it is in another" in text
    block = render_facts([local, common])[0]
    assert "project or topic preference overrides a global one" in block
    assert "even if the global one is pinned" in block


def test_an_override_hides_the_global_default_where_it_applies(tmp_path):
    service = make_service(tmp_path)
    common = write(service, "默认用中文回答。", kind="preference", subject="user", space=GLOBAL_SPACE_ID, pin=True).fact
    brief = write(service, "回答尽量简短。", kind="preference", subject="user", space=GLOBAL_SPACE_ID).fact
    local = write(service, "只在这个仓库里，回答用英文。", kind="preference", subject="user", overrides=common.id).fact
    assert local.overrides == (common.id,)
    text = _instructions(service)
    # Models follow a visible global default whenever it matches the question's language.
    assert local.content in text and brief.content in text and common.content not in text
    view = build_resident(service, space_ids=[GLOBAL_SPACE_ID, REPO], current_space=REPO)
    assert common.id not in view.text
    # Rewording the global default does not undo the override; elsewhere it still applies.
    reworded = write(service, "默认用日语回答。", kind="preference", subject="user", space=GLOBAL_SPACE_ID,
                     supersedes=common.id).fact
    assert reworded.content not in _instructions(service)
    other = repo_space_id("proj-b")
    assert reworded.content in _instructions(service, current=other, spaces=[GLOBAL_SPACE_ID, other])


def test_selector_never_sees_an_overridden_default(tmp_path):
    selector = ScriptedSelector()
    service = make_service(tmp_path, selector=selector)
    common = write(service, "默认用中文回答。", kind="preference", subject="user", space=GLOBAL_SPACE_ID).fact
    write(service, "只在这个仓库里，回答用英文。", kind="preference", subject="user", overrides=common.id)
    write(service, "发布前要先跑回归测试。")
    prepare_turn_context(service, "默认用什么语言回答？", space_ids=[GLOBAL_SPACE_ID, REPO], project_id="proj-a",
                         current_space=REPO)
    assert selector.calls and all(common.id not in call["facts"] for call in selector.calls)
