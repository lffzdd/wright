"""Lessons from finished work: when they are asked for, what is kept, and what takes them away."""

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.memory.helpers import episode
from tests.memory.test_extraction_batches import reply
from tests.memory.test_tools_and_manager import _setup
from wright.application.memory.extract import ExtractionTurn
from wright.application.memory.lessons import (
    LESSON_SYSTEM_PROMPT,
    lesson_packet,
    worth_asking,
)
from wright.application.memory.llm_util import SideQueryResult
from wright.application.memory.projection import (
    candidate_summary,
    render_episode_for_budget,
)
from wright.domain.model.memory import EpisodeRecord, EvidenceRef, Lesson
from wright.domain.policy.memory.lesson import supported_outcome

PROPOSAL = {
    "task": "跑测试", "situation": "pytest 报 No module named playwright", "actions": "先直接跑，后来加 --group e2e 才通过",
    "outcome": "success", "lesson": "跑浏览器测试要加 --group e2e", "applies_when": "运行 tests/e2e_web",
    "source_refs": ["s3", "s2"],
}


def tool(number, ok, text, root="r1"):
    return {"id": f"ev-t-{number}", "kind": "tool_observation", "summary": text, "command": text, "ok": ok,
            "tool_call_id": f"c{number}", "session_id": "s", "root_run_id": root, "execution_status": ""}


def said(text, root="r1"):
    return {"id": "ev-u-1", "kind": "user_statement", "summary": text, "message_id": "m1",
            "session_id": "s", "root_run_id": root}


def turn(*evidence, root="r1", status="completed"):
    return ExtractionTurn(f"ep-{root}", root, "s", "alpha-0123456789abcdef", tuple(evidence), status=status)


FAILED_THEN_FIXED = (said("跑一下浏览器测试"), tool(1, False, "pytest tests/e2e_web"),
                     tool(2, True, "pytest --group e2e tests/e2e_web"))


@pytest.mark.parametrize(("turns", "asked"), [
    ([turn(said("看看结构"), tool(1, True, "ls"))], False),
    ([turn(said("你好"))], False),
    ([turn(said("你好")), turn(said("用 pnpm"), root="r2")], False),
    ([turn(*FAILED_THEN_FIXED)], True),
    ([turn(said("重构"), tool(1, True, "ls"), status="cancelled")], True),
    ([turn(said("改一下"), tool(1, True, "ls")), turn(said("不对，要改模板"), root="r2")], True),
    ([turn(*FAILED_THEN_FIXED), turn(said("上面这些不要记住"), root="r2")], False),
])
def test_the_model_is_asked_only_when_something_went_wrong_or_was_corrected(turns, asked):
    assert worth_asking(turns) is asked


@pytest.mark.parametrize(("claimed", "cited", "kept"), [
    ("success", FAILED_THEN_FIXED, "success"),
    ("success", FAILED_THEN_FIXED[:2], "uncertain"),
    ("success", (*FAILED_THEN_FIXED[:2], said("好了，现在可以了")), "success"),
    ("success", (said("修一下"),), "uncertain"),
    ("failed", FAILED_THEN_FIXED, "failed"),
])
def test_success_needs_a_step_that_worked_after_the_failure(claimed, cited, kept):
    assert supported_outcome(claimed, cited) == kept


def test_a_long_batch_keeps_the_dialogue_and_the_failures():
    noise = [tool(number, True, "x" * 480) for number in range(10, 60)]
    packet, sources = lesson_packet([turn(said("改接口"), *noise, tool(1, False, "make gen"))])
    assert {"ev-u-1", "ev-t-1"} <= {item["id"] for _turn, item in sources.values()} and len(sources) < 40
    assert len(packet) < 10_500 and packet.index("改接口") < packet.index("make gen") and "left out" in packet


def stored(manager, root="r1"):
    record = replace(
        episode(f"ep-{root}", project=manager.current_project_id, goal="跑浏览器测试"), session_id="s", root_run_id=root,
        evidence=tuple(EvidenceRef.from_dict(dict(item)) for item in FAILED_THEN_FIXED),
    )
    return manager.service.save_episode(record)


def flush(manager, *proposals, content=None, turns=None):
    """Run one batch whose fact extraction finds nothing."""
    def answer(system, _packet):
        if system != LESSON_SYSTEM_PROMPT:
            return reply()
        body = content if content is not None else json.dumps({"lessons": proposals})
        return SideQueryResult(body, False, "", None, 1, "mock")

    manager._side_query = Mock(side_effect=answer)
    turns = turns or [turn(*FAILED_THEN_FIXED)]
    manager._batch = {item.root_run_id: replace(item, project_id=manager.current_project_id) for item in turns}
    session = SimpleNamespace(session_id="s", semantic_extract_receipts={
        item.root_run_id: {"status": "queued"} for item in turns})
    manager.flush_extraction(session)
    return manager.meter.lessons[-1] if manager.meter.lessons else None


def test_a_lesson_is_kept_on_its_episode_and_survives_storage(tmp_path):
    manager, _ = _setup(tmp_path)
    stored(manager)
    assert flush(manager, PROPOSAL).written == 1
    [lesson] = manager.service.get_episode("ep-r1").lessons
    assert lesson.lesson == PROPOSAL["lesson"] and lesson.outcome == "success"
    assert ["local=ev-t-1" in item for item in lesson.sources] == [True, False]
    record = manager.service.get_episode("ep-r1")
    assert EpisodeRecord.from_dict(record.to_dict()) == record
    # The same batch again adds nothing.
    assert flush(manager, PROPOSAL).written == 0


@pytest.mark.parametrize("change", [
    {"source_refs": ["s9"]}, {"source_refs": []}, {"lesson": " "}, {"outcome": "great"},
    {"lesson": "用 key " + "sk-" + "proj-" + "a1B2" * 10 + " 登录"}, {"situation": "用户最近确诊糖尿病"},
])
def test_an_unsupported_or_private_lesson_is_dropped_alone(tmp_path, change):
    manager, _ = _setup(tmp_path)
    stored(manager)
    seen = flush(manager, {**PROPOSAL, **change}, {**PROPOSAL, "lesson": "另一条"})
    assert seen.written == 1 and seen.reason_codes
    assert [item.lesson for item in manager.service.get_episode("ep-r1").lessons] == ["另一条"]


@pytest.mark.parametrize("content", ["not json", "[]", '{"lessons": 3}', '{"lessons": [3]}'])
def test_a_malformed_answer_writes_nothing(tmp_path, content):
    manager, _ = _setup(tmp_path)
    stored(manager)
    assert flush(manager, content=content).status == "invalid"
    assert manager.service.get_episode("ep-r1").lessons == ()


def two_turn_lesson(manager):
    stored(manager)
    stored(manager, "r2")
    flush(manager, {**PROPOSAL, "source_refs": ["s2", "s4"]},
          turns=[turn(*FAILED_THEN_FIXED), turn(said("要加 --group", "r2"), root="r2")])
    assert manager.service.get_episode("ep-r2").lessons and not manager.service.get_episode("ep-r1").lessons


def test_forgetting_or_rewinding_any_source_takes_the_lesson(tmp_path):
    manager, _ = _setup(tmp_path / "a")
    two_turn_lesson(manager)
    manager.service.forget("ep-r1", actor="user")
    assert manager.service.get_episode("ep-r2").lessons == ()

    manager, _ = _setup(tmp_path / "b")
    two_turn_lesson(manager)
    manager.service.discard_episodes(["ep-r1"], session_id="s")
    assert manager.service.get_episode("ep-r2").lessons == ()


def test_a_late_lesson_from_a_forgotten_turn_is_not_written(tmp_path):
    manager, _ = _setup(tmp_path)
    stored(manager)
    source = "sess=s;root=r0;msg=m;ep=ep-r0"
    stored(manager, "r0")
    manager.service.forget("ep-r0", actor="user")
    lesson = Lesson("t", "l", "w", "success", sources=(source,))
    assert manager.service.add_lessons("ep-r1", [lesson]) == 0


def test_recall_shows_the_lesson_and_never_half_of_it():
    lesson = Lesson("跑测试", "跑浏览器测试要加 --group e2e", "运行 tests/e2e_web", "success", actions="先直接跑 " * 60)
    record = replace(episode("ep-1", goal="跑测试", outcome="o" * 3000), lessons=(lesson,))
    assert "--group e2e" in candidate_summary(record, char_budget=320)
    text = render_episode_for_budget(record, token_limit=400)
    assert "lesson: 跑浏览器测试要加 --group e2e" in text and "applies when: 运行 tests/e2e_web" in text
    small = render_episode_for_budget(record, token_limit=70)
    assert small and ("lesson:" not in small or f"lesson: {lesson.lesson}\n" in small)


def test_search_finds_an_episode_by_its_lesson(tmp_path):
    manager, _ = _setup(tmp_path)
    stored(manager)
    flush(manager, {**PROPOSAL, "applies_when": "遇到 frobnicate 报错"})
    [hit] = manager.service.search("frobnicate", space_ids=[manager.repo_space_id])
    assert hit.id == "ep-r1"
