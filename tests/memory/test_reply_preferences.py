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
        reply = '{"declined":[],"facts":[{"action":"create","scope":"project","content":"用英文回答","kind":"preference","source_refs":["ev-u-2"]}]}'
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


def _save_reply(tools, content, *, space="global", **options):
    return tools["memory_write"].call({
        "kind": "preference", "subject": "user", "space": space,
        "content": content, **options,
    })


@pytest.mark.parametrize(("target", "said", "shortened"), [
    ("repo", "只在这个仓库里，今后请用英文回答。", "今后请用英文回答。"),
    ("repo", "Only in this project, reply in English by default.", "reply in English by default."),
    ("personal:旅行", "只在旅行这个话题里，以后请用英文回答。", "以后请用英文回答。"),
])
def test_local_exception_cannot_be_saved_over_global_even_if_model_drops_scope(
    tmp_path, target, said, shortened
):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "用户默认希望用中文交流。", pin=True)
    if target.startswith("personal:"):
        manager.enter_space("旅行")
    manager.observe_session(_session(said))
    for content in (said, shortened):
        for replace_id in ("", old.id):
            result = _save_reply(tools, content, supersedes=replace_id)
            assert not result.ok and "scope" in result.err
    assert manager.service.list_facts(statuses=None) == [old]
    saved = _save_reply(tools, said, space=target)
    assert saved.ok and not saved.data.get("superseded")
    assert manager.service.get_fact(old.id) == old


def test_conflicting_default_requires_one_matching_target(tmp_path):
    manager, tools = _setup(tmp_path)
    prior = preference(manager, "global", "用户默认希望用中文交流。", pin=True)
    length = preference(manager, "global", "请简短回复。")
    local = preference(manager, manager.repo_space_id, "默认用日语回答。")
    manager.resident_block()
    said = "以后默认用英文回答。"
    manager.observe_session(_session(said))
    for wrong in ("", length.id):
        result = _save_reply(tools, said, supersedes=wrong)
        assert not result.ok and result.data["status"] == "rejected"
        assert prior.id in result.err and "supersedes" in result.err and "pin=true" in result.err
        assert prior.content not in result.err and local.id not in result.err
        assert len(manager.service.list_facts(statuses=None)) == 3
    saved = _save_reply(tools, said, supersedes=prior.id, pin=True)
    assert saved.ok and saved.data["superseded"] == prior.id
    assert saved.data["fact"]["tier"] == "pinned"
    assert manager.service.get_fact(prior.id).superseded_by == saved.data["fact"]["id"]
    assert manager.service.get_fact(length.id) == length
    assert manager.service.get_fact(local.id) == local
    assert prior.id not in manager.resident_block()


def test_ambiguous_language_defaults_require_clarification(tmp_path):
    manager, tools = _setup(tmp_path)
    a = preference(manager, "global", "默认用中文回复。")
    b = preference(manager, "global", "默认用英文回复。")
    said = "默认用日语回复。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said, supersedes=a.id)
    assert not result.ok and result.data["status"] == "needs_user"
    assert {f.id for f in manager.service.list_facts(statuses=None)} == {a.id, b.id}


def test_changing_project_language_leaves_global_and_conditional_records_alone(tmp_path):
    manager, tools = _setup(tmp_path)
    common = preference(manager, "global", "默认用中文回复。")
    repo = manager.repo_space_id
    prior = preference(manager, repo, "只在这个仓库里，今后请用英文回答。")
    conditional = preference(manager, repo, "只在写文档时默认用英文回答。")
    said = "只在这个仓库里，以后默认用日语回答。"
    manager.observe_session(_session(said))
    missing = _save_reply(tools, said, space="repo")
    assert not missing.ok and prior.id in missing.err
    assert common.id not in missing.err and conditional.id not in missing.err
    saved = _save_reply(tools, said, space="repo", supersedes=prior.id)
    assert saved.ok and saved.data["superseded"] == prior.id
    assert manager.service.get_fact(common.id) == common
    assert manager.service.get_fact(conditional.id) == conditional


def test_scope_check_does_not_mix_independent_statements(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回答。")
    manager.observe_session(_session("只在这个仓库里，请简短回答。以后默认用英文回答。"))
    saved = _save_reply(tools, "以后默认用英文回答。", supersedes=old.id)
    assert saved.ok and saved.data["superseded"] == old.id


def test_conditional_language_exception_cannot_remove_the_unconditional_default(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回复。")
    said = "只在练习英语时，默认用英文回复。"
    manager.observe_session(_session(said))
    for content in ("默认用英文回复。", said):
        result = _save_reply(tools, content, supersedes=old.id)
        assert not result.ok
    assert manager.service.list_facts() == [old]
    saved = _save_reply(tools, said)
    assert saved.ok and len(manager.service.list_facts()) == 2


@pytest.mark.parametrize("wrong", [{"subject": "project"}, {"kind": "fact"}])
def test_misclassified_exception_cannot_displace_a_user_default(tmp_path, wrong):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回复。")
    said = "只在这个项目里，以后默认用英文回答。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said, supersedes=old.id, **wrong)
    assert not result.ok and manager.service.list_facts() == [old]


def test_global_language_change_cannot_overwrite_a_project_exception(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, manager.repo_space_id, "默认用中文回复。")
    manager.observe_session(_session("全局默认改用英文回答。"))
    result = _save_reply(tools, "默认改用英文回答。", space="repo", supersedes=old.id)
    assert not result.ok and manager.service.list_facts() == [old]


def test_wrong_language_cannot_use_word_overlap_to_replace_the_original(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回答。")
    manager.observe_session(_session("以后默认用日语回答。"))
    result = _save_reply(tools, "以后默认用英文回答。", supersedes=old.id)
    assert not result.ok and manager.service.list_facts() == [old]


def test_closed_topic_never_returns_an_id_in_a_conflict_hint(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.service.ensure_personal_space("旅行")
    prior = preference(manager, topic.id, "默认用中文回答。")
    manager.observe_session(_session("记到旅行话题，默认用英文回答。"))
    result = _save_reply(tools, "默认用英文回答。", space=topic.id)
    assert prior.id not in str(result) and prior.content not in str(result)
    assert manager.service.list_facts(statuses=None) == [prior]
    assert not result.ok and "supersedes" not in result.err


def test_current_topic_scope_is_not_a_literal_topic_name(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("旅行")
    prior = preference(manager, "global", "默认用中文回答。")
    said = "只在这个话题里，以后默认用日语回答。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said, space=topic)
    assert result.ok and result.data["fact"]["space_id"] == topic
    assert manager.service.get_fact(prior.id) == prior


def test_named_topic_must_match_the_actual_destination(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("装修")
    manager.observe_session(_session("只在旅行这个话题里，以后默认用日语回答。"))
    result = _save_reply(tools, "以后默认用日语回答。", space=topic)
    assert not result.ok and not manager.service.list_facts()
    assert manager.service.get_space("personal:旅行") is None
