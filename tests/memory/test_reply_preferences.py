"""Reply defaults use the current conversation scope, independently of pinning."""

from dataclasses import replace

import pytest

from tests.memory.helpers import ScriptedSelector, episode, write
from tests.memory.test_tools_and_manager import _session, _setup, _snapshot
from wright.application.memory.extract import extract_from_snapshot
from wright.application.memory.llm_util import SideQueryResult


def preference(manager, space, text, *, pin=False):
    return write(
        manager.service,
        text,
        kind="preference",
        subject="user",
        space=space,
        pin=pin,
    ).fact


def test_topic_suspends_project_preferences_but_keeps_project_facts_readable(tmp_path):
    manager, tools = _setup(tmp_path)
    repo = manager.repo_space_id
    global_pref = preference(manager, "global", "用户默认希望用中文交流。", pin=True)
    project_pref = preference(manager, repo, "只在本项目用英文回答。", pin=True)
    project_fact = write(manager.service, "This project uses uv.", space=repo).fact
    topic = manager.enter_space("旅行")
    local_pref = preference(manager, topic, "在旅行话题里，请用日语回答。")

    resident = manager.resident_block()
    assert project_pref.id not in resident
    assert project_fact.id in resident
    assert global_pref.id in resident and local_pref.id in resident
    assert "personal:旅行" in resident
    assert tools["memory_read"].call({"id": project_pref.id}).ok
    manager.leave_space()
    resident = manager.resident_block()
    assert project_pref.id in resident and global_pref.id in resident
    assert local_pref.id not in resident


def test_selector_cannot_reintroduce_project_default_during_personal_conversation(
    tmp_path,
):
    manager, _ = _setup(tmp_path)
    repo = manager.repo_space_id
    project = preference(manager, repo, "本仓库默认用英语回答。")
    topic = manager.enter_space("旅行")
    local = preference(manager, topic, "旅行话题用日语回答。")
    common = preference(manager, "global", "用公制单位。")
    manager.service.selector = selector = ScriptedSelector(
        facts=[project.id, common.id, local.id]
    )
    session = _session("旅行时如何把距离换算成公制单位？")
    session.project_root = tmp_path / "proj"
    session.agent_root_turn_id = "turn"
    session.current_goal = lambda: "旅行时如何把距离换算成公制单位？"
    result = manager.recall_for_turn(session)
    assert len(selector.calls) == 1
    assert project.id not in selector.calls[0]["facts"]
    assert project.id not in result.fact_text
    assert local.id in result.fact_text and common.id in result.fact_text
    write(manager.service, "Other project fact", space=repo)
    assert manager.recall_for_turn(session).fact_text == result.fact_text
    assert len(selector.calls) == 1


def test_unverified_project_preference_cannot_bypass_the_user_wording_check(tmp_path):
    manager, tools = _setup(tmp_path)
    said = "只在这个仓库里，今后请用英文回答，其他项目继续保持原来的习惯。"
    manager.observe_session(_session(said))
    args = {
        "kind": "preference",
        "subject": "project",
        "space": "repo",
        "content": "Reply in English in this repository.",
    }
    failed = tools["memory_write"].call(args)
    assert not failed.ok and "original language" in failed.err
    assert not manager.service.list_facts()
    saved = tools["memory_write"].call({**args, "subject": "user", "content": said})
    assert saved.ok
    assert saved.data["fact"]["space_id"] == manager.repo_space_id
    assert manager.service.get_fact(saved.data["fact"]["id"]).is_user_preference


@pytest.mark.parametrize(
    "user,content",
    [
        ("这次用英文回答，解释一下什么是单元测试。", "用英文回答"),
        ("仅这轮请用日语回复。", "请用日语回复"),
        ("For this reply only, please respond in French.", "Please respond in French."),
        ("Answer in Spanish just this once.", "Answer in Spanish"),
    ],
)
def test_temporary_reply_cannot_create_or_replace_a_saved_default(
    tmp_path, user, content
):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "用户默认希望用中文交流。", pin=True)
    manager.observe_session(_session(user))
    for target in ("", old.id):
        result = tools["memory_write"].call(
            {
                "kind": "preference",
                "subject": "user",
                "space": "global",
                "content": content,
                "supersedes": target,
            }
        )
        assert not result.ok and "temporary" in result.err.lower()
    assert manager.service.list_facts(statuses=None) == [old]


def test_independent_lasting_preference_survives_a_temporary_instruction(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("这次用英文回答。以后默认用中文交流。"))
    saved = tools["memory_write"].call(
        {
            "subject": "user",
            "kind": "preference",
            "space": "global",
            "content": "以后默认用中文交流。",
        }
    )
    assert saved.ok and saved.data["fact"]["origin"] == "user_stated"


def test_temporary_request_cannot_be_cited_by_extractor_on_a_mixed_turn(tmp_path):
    manager, _ = _setup(tmp_path)
    record = episode("ep-one", project=manager.current_project_id)
    snapshot = _snapshot(record)
    ref = snapshot["episode"]["evidence"][0]
    snapshot["episode"]["evidence"].append(
        {**ref, "id": "ev-u-2", "message_id": "m3", "summary": "这次用英文回答。"}
    )

    def query(_system, packet):
        assert "ev-u-1" in packet
        reply = '{"facts":[{"action":"create","content":"用英文回答","kind":"preference","source_refs":["ev-u-2"]}]}'
        return SideQueryResult(reply, False, "", None, 1, "mock")

    outcome = extract_from_snapshot(
        snapshot, query=query, directory=None, service=manager.service
    )
    assert outcome.attempted and not outcome.written
    assert "unknown_source_ref" in outcome.reason_codes


def test_temporary_suffix_cannot_override_a_separate_standing_default(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("以后默认用中文回答。这次用英文回答。"))
    args = {"kind": "preference", "space": "global", "subject": "user"}
    assert not tools["memory_write"].call({**args, "content": "用英文回答"}).ok
    assert tools["memory_write"].call({**args, "content": "以后默认用中文回答。"}).ok


def test_topic_selector_skips_linked_project_preference_episode(tmp_path):
    manager, _ = _setup(tmp_path)
    fact = preference(
        manager, manager.repo_space_id, "旅行时差相关问题统一用英语回答。"
    )
    linked = replace(
        episode("ep-project", project=manager.current_project_id, goal=fact.content),
        memory_fact_id=fact.id,
    )
    manager.service.save_episode(linked)
    work = episode(
        "ep-work",
        project=manager.current_project_id,
        goal="旅行时差相关功能做过哪些测试？",
    )
    manager.service.save_episode(work)
    manager.enter_space("旅行")
    manager.service.selector = selector = ScriptedSelector(
        episodes=[linked.id, work.id]
    )
    session = _session("旅行时差相关问题")
    session.agent_root_turn_id = "turn"
    session.project_root = tmp_path / "proj"
    session.current_goal = lambda: "旅行时差相关问题"
    result = manager.recall_for_turn(session)
    assert linked.id not in selector.calls[0]["episodes"]
    assert result.selected_episode_ids == (work.id,)


@pytest.mark.parametrize("space", ["repo", "personal"])
def test_local_default_does_not_freeze_the_current_global_fallback(tmp_path, space):
    manager, tools = _setup(tmp_path)
    common = preference(manager, "global", "用户默认希望用中文交流。", pin=True)
    if space == "personal":
        target = manager.enter_space("旅行")
        said = "只在旅行这个话题里，以后请用英文回答。"
    else:
        target = manager.repo_space_id
        said = "只在这个仓库里，今后请用英文回答。"
    manager.observe_session(_session(said))
    args = {
        "kind": "preference",
        "subject": "user",
        "space": target,
        "why": "The global default stays Chinese in other contexts.",
    }
    extra = tools["memory_write"].call({**args, "content": said + "其他地方仍用中文。"})
    assert not extra.ok and manager.service.list_facts() == [common]
    saved = tools["memory_write"].call({**args, "content": said})
    assert saved.ok
    local = manager.service.get_fact(saved.data["fact"]["id"])
    assert local.content == said and not local.why and local.is_user_preference
    write(
        manager.service,
        "默认用日语回答。",
        space="global",
        kind="preference",
        subject="user",
        supersedes=common.id,
    )
    block = manager.resident_block()
    assert "中文" not in block and "日语" in block and "英文" in block
