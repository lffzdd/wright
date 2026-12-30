"""Reply defaults use the current conversation scope, independently of pinning."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from tests.memory.helpers import Clock, ScriptedSelector, episode, write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup, _snapshot
from wright.application.memory.extract import extract_from_snapshot
from wright.application.memory.llm_util import SideQueryResult
from wright.application.memory.turn_snapshot import turn_handled_facts
from wright.domain.model.tool import ToolCall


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
    project_fact = write(manager.service, "Use uv in this project.", space=repo, kind="rule", subject="project").fact
    topic = manager.enter_space("旅行")
    local_pref = preference(manager, topic, "在旅行话题里，请用日语回答。")

    resident, instructions = manager.resident_block(), manager.reply_instructions()
    assert project_pref.content not in resident + instructions
    assert project_fact.id in resident
    assert global_pref.content in instructions and local_pref.content in instructions
    assert "personal:旅行" in resident and "personal:旅行" in instructions
    assert tools["memory_read"].call({"id": project_pref.id}).ok
    manager.leave_space()
    instructions = manager.reply_instructions()
    assert project_pref.content in instructions and global_pref.content in instructions
    assert local_pref.content not in instructions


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
    # Defaults in scope are standing instructions; none of them goes through the selector.
    for call in selector.calls:
        assert not {project.id, local.id, common.id} & set(call["facts"])
    assert not result.fact_text
    instructions = manager.reply_instructions()
    assert project.content not in instructions
    assert local.content in instructions and common.content in instructions


def test_unverified_project_preference_cannot_bypass_the_user_wording_check(tmp_path):
    manager, tools = _setup(tmp_path)
    said = "只在这个仓库里，今后请用英文回答，其他项目继续保持原来的习惯。"
    manager.observe_session(_session(said))
    args = {
        "kind": "rule",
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
        "separate": True,  # Exercise coexistence without copying the inherited value.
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
    block = manager.reply_instructions()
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
    saved = _save_reply(tools, said, space=target, overrides=old.id)
    assert saved.ok and not saved.data.get("superseded")
    assert manager.service.get_fact(old.id) == old


def _related(result):
    return [item["id"] for item in result.data["related"]]


def test_changed_default_shows_the_model_the_defaults_in_that_space(tmp_path):
    manager, tools = _setup(tmp_path)
    prior = preference(manager, "global", "用户默认希望用中文交流。", pin=True)
    local = preference(manager, manager.repo_space_id, "默认用日语回答。")
    manager.resident_block()
    said = "以后默认用英文回答。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said)
    assert not result.ok and result.data["status"] == "needs_decision"
    assert prior.id in _related(result) and local.id not in _related(result)
    assert len(manager.service.list_facts(statuses=None)) == 2
    saved = _save_reply(tools, said, supersedes=prior.id)
    assert saved.ok and saved.data["superseded"] == prior.id
    # Replacing a pinned default keeps the pin without the model asking for it.
    assert saved.data["fact"]["tier"] == "pinned"
    assert manager.service.get_fact(local.id) == local
    assert prior.id not in manager.resident_block()


def test_several_defaults_are_all_shown_and_none_changed(tmp_path):
    manager, tools = _setup(tmp_path)
    a = preference(manager, "global", "默认用中文回复。")
    b = preference(manager, "global", "默认用英文回复。")
    said = "默认用日语回复。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said)
    assert result.data["status"] == "needs_decision" and set(_related(result)) == {a.id, b.id}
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
    assert not missing.ok and prior.id in _related(missing) and common.id not in _related(missing)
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


def test_conditional_exception_saved_separately_keeps_the_default(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回复。")
    said = "只在练习英语时，默认用英文回复。"
    manager.observe_session(_session(said))
    asked = _save_reply(tools, said)
    assert asked.data["status"] == "needs_decision" and old.id in _related(asked)
    saved = _save_reply(tools, said, separate=True)
    assert saved.ok and not saved.data.get("superseded")
    assert manager.service.get_fact(old.id) == old and len(manager.service.list_facts()) == 2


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


def test_closed_topic_never_returns_an_id_in_a_related_hint(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.service.ensure_personal_space("旅行")
    prior = preference(manager, topic.id, "默认用中文回答。")
    manager.observe_session(_session("记到旅行话题，默认用英文回答。"))
    result = _save_reply(tools, "默认用英文回答。", space=topic.id)
    # A direct one-off save is kept beside the closed topic's records without showing them.
    assert prior.id not in str(result) and prior.content not in str(result)
    assert result.ok and manager.service.get_fact(prior.id) == prior


def test_current_topic_scope_is_not_a_literal_topic_name(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("旅行")
    prior = preference(manager, "global", "默认用中文回答。")
    said = "只在这个话题里，以后默认用日语回答。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said, space=topic, overrides=prior.id)
    assert result.ok and result.data["fact"]["space_id"] == topic
    assert manager.service.get_fact(prior.id) == prior


def test_named_topic_must_match_the_actual_destination(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("装修")
    manager.observe_session(_session("只在旅行这个话题里，以后默认用日语回答。"))
    result = _save_reply(tools, "以后默认用日语回答。", space=topic)
    assert not result.ok and not manager.service.list_facts()
    assert manager.service.get_space("personal:旅行") is None


def test_override_must_link_the_users_narrower_preference_to_a_global_one(tmp_path):
    manager, tools = _setup(tmp_path)
    repo = manager.repo_space_id
    common = preference(manager, "global", "默认用中文回答。")
    fact = write(manager.service, "This project uses uv.", space=repo).fact
    said = "只在这个仓库里，回答用英文。"
    manager.observe_session(_session(said))
    args = {"kind": "preference", "subject": "user", "content": said}
    # Only a global user preference can be overridden, and only from a narrower space.
    for bad in ({"space": repo, "overrides": fact.id}, {"space": "global", "overrides": common.id}):
        result = tools["memory_write"].call({**args, **bad})
        assert not result.ok
    inferred = write(manager.service, "Probably likes English.", space=repo, kind="preference",
                     subject="user", actor="agent", overrides=common.id)
    assert inferred.status == "rejected"
    saved = tools["memory_write"].call({**args, "space": repo, "overrides": common.id})
    assert saved.ok, saved.err
    local = manager.service.get_fact(saved.data["fact"]["id"])
    assert local.overrides == (common.id,)
    instructions = manager.reply_instructions()
    assert said in instructions and common.content not in instructions
    # Rewording the local preference keeps the override.
    manager.observe_session(_session("只在这个仓库里，回答用英文，代码注释也用英文。"))
    reworded = tools["memory_write"].call({**args, "space": repo, "supersedes": local.id,
                                            "content": "只在这个仓库里，回答用英文，代码注释也用英文。"})
    assert reworded.ok, reworded.err
    assert manager.service.get_fact(reworded.data["fact"]["id"]).overrides == (common.id,)


@pytest.mark.parametrize("scope", ["repo", "topic"])
def test_archiving_an_override_restores_the_current_global_default(tmp_path, scope):
    manager, _ = _setup(tmp_path)
    service = manager.service
    space = manager.repo_space_id if scope == "repo" else manager.enter_space("旅行")
    original = preference(manager, "global", "默认用中文回答。")
    local = write(service, "只在这里用英文回答。", space=space, kind="preference",
                  subject="user", overrides=original.id).fact
    updated = write(service, "默认用日语回答。", space="global", kind="preference",
                    subject="user", supersedes=original.id).fact
    assert local.id in manager.reply_instructions() and updated.id not in manager.reply_instructions()
    service.update_fact(local.id, actor="user", tier="archived")
    instructions = manager.reply_instructions()
    assert updated.id in instructions and original.id not in instructions
    assert local.id not in instructions + manager.resident_block()
    assert manager.tool_item(local.id, write=False).tier == "archived"
    service.update_fact(local.id, actor="user", tier="indexed")
    assert local.id in manager.reply_instructions() and updated.id not in manager.reply_instructions()


def test_selector_cannot_reintroduce_archived_override_or_its_episode(tmp_path):
    manager, _ = _setup(tmp_path)
    service = manager.service
    common = preference(manager, "global", "默认用中文回答。")
    local = write(manager.service, "项目发布说明一律用英语回答。", space=manager.repo_space_id,
                  kind="preference", subject="user", overrides=common.id).fact
    service.update_fact(local.id, actor="user", tier="archived")
    linked = replace(episode("ep-old", project=manager.current_project_id, goal=local.content),
                     memory_fact_id=local.id)
    service.save_episode(linked)
    other = write(service, "项目发布说明放在 changelog。", space=manager.repo_space_id).fact
    service.update_fact(other.id, actor="user", tier="archived")
    service.selector = selector = ScriptedSelector(facts=[local.id, other.id], episodes=[linked.id])
    session = _session("项目发布说明用英语回答吗？")
    session.agent_root_turn_id = "turn"
    session.project_root = tmp_path / "proj"
    session.current_goal = lambda: "项目发布说明用英语回答吗？"
    result = manager.recall_for_turn(session)
    assert result.selected_fact_ids == (other.id,)
    assert not result.selected_episode_ids
    assert all(local.id not in call["facts"] and linked.id not in call["episodes"] for call in selector.calls)


def test_archiving_an_override_drops_its_already_selected_episode(tmp_path):
    manager, _ = _setup(tmp_path)
    common = preference(manager, "global", "默认用中文回答。")
    local = write(manager.service, "测试说明用法语回答。", space=manager.repo_space_id,
                  kind="preference", subject="user", overrides=common.id).fact
    linked = replace(episode("ep-linked", project=manager.current_project_id, goal=local.content),
                     memory_fact_id=local.id)
    manager.service.save_episode(linked)
    manager.service.selector = ScriptedSelector(episodes=[linked.id])
    session = _session("测试说明用什么语言？")
    session.agent_root_turn_id = "turn"
    session.project_root = tmp_path / "proj"
    session.current_goal = lambda: "测试说明用什么语言？"
    assert linked.id in manager.recall_for_turn(session).selected_episode_ids
    manager.service.update_fact(local.id, actor="user", tier="archived")
    assert not manager.recall_for_turn(session).selected_episode_ids


def test_an_override_holds_until_the_user_sets_it_aside(tmp_path):
    manager, _ = _setup(tmp_path)
    service = manager.service
    service.clock = clock = Clock()
    common = preference(manager, "global", "全局默认用中文回答。", pin=True)
    local = write(service, "本仓库用英文回答。", space=manager.repo_space_id, kind="preference",
                  subject="user", overrides=common.id).fact
    assert common.id not in manager.resident_block() and local.id in manager.reply_instructions()
    generation = service.resident_generation
    # What the user said does not wear off. Only they set it aside.
    clock.advance(days=400)
    service.consolidate()
    assert service.get_fact(local.id).tier == "indexed" and local.id in manager.reply_instructions()
    service.update_fact(local.id, tier="archived", actor="user")
    assert service.resident_generation > generation
    assert common.id in manager.reply_instructions() and common.id not in manager.resident_block()
    assert local.id not in manager.reply_instructions()


def test_superseded_fact_cannot_return_via_its_write_episode(tmp_path):
    manager, _ = _setup(tmp_path)
    service = manager.service
    old = write(service, "仓库的服务端口是 8021", space=manager.repo_space_id).fact
    linked = replace(episode("ep-port", project=manager.current_project_id, goal=old.content),
                     memory_fact_id=old.id)
    service.save_episode(linked)
    service.selector = selector = ScriptedSelector(episodes=[linked.id])
    session = _session("服务端口是多少？")
    session.agent_root_turn_id = "turn"
    session.project_root = tmp_path / "proj"
    session.current_goal = lambda: "服务端口是多少？"
    assert linked.id in manager.recall_for_turn(session).selected_episode_ids
    write(service, "仓库的服务端口是 8022", space=manager.repo_space_id, supersedes=old.id)
    cached = manager.recall_for_turn(session)
    session.agent_root_turn_id = "next"
    fresh = manager.recall_for_turn(session)
    assert not cached.selected_episode_ids and not fresh.selected_episode_ids
    assert linked.id not in selector.calls[-1]["episodes"]
    assert service.get_episode(linked.id) == linked


@pytest.mark.parametrize(("space", "original", "answer"), [
    ("global", "以后默认用英文回答我。", "对，我用中文问的时候也用英文。"),
    ("repo", "只在这个仓库里，以后回答用英文。", "是的，一般问题和我用中文问的时候都用英文。"),
    ("personal:旅行", "在旅行话题里默认用日语回答。", "对，我用中文或英文问的时候也用日语。"),
    ("global", "Please reply in Japanese by default from now on.", "Yes, even when I write in English or Chinese."),
])
def test_clarification_can_append_the_users_actual_reply(tmp_path, space, original, answer):
    manager, tools = _setup(tmp_path)
    if space.startswith("personal:"):
        manager.enter_space("旅行")
    destination = manager.current_space_id if space == "repo" else space
    overrides = ""
    if space != "global":
        overrides = preference(manager, "global", "默认用中文回答。").id
    before = write(manager.service, original, kind="preference", subject="user", space=destination,
                   pin=True, overrides=overrides).fact
    manager.observe_session(_session(answer))
    proposal = original + (" " if original.endswith(".") else "") + answer
    result = _save_reply(tools, proposal, space=space, supersedes=before.id)
    assert result.ok, result.err
    saved = manager.service.get_fact(result.data["fact"]["id"])
    assert saved.content == proposal and saved.origin == "user_stated"
    assert saved.overrides == before.overrides and saved.tier == "pinned"
    assert manager.service.get_fact(before.id).superseded_by == saved.id
    instructions = manager.reply_instructions()
    assert proposal in instructions and before.id not in instructions
    if overrides:
        assert overrides not in instructions


@pytest.mark.parametrize(("answer", "addition"), [
    ("对。", "即使我用中文提问也用英文。"),
    ("对。", "对。"),
    ("Yes.", "Yes."),
    ("这次用英文回答。", "这次用英文回答。"),
    ("「即使我用中文提问也用英文。」", "即使我用中文提问也用英文。"),
    ("我用中文提问时也用英文吗？", "我用中文提问时也用英文。"),
    ("我用中文提问时不用英文。", "我用中文提问时用英文。"),
    ("只在这个仓库里，回答用日语。", "只在这个仓库里，回答用日语。"),
    ("我用中文提问时也用英文。别保存。", "我用中文提问时也用英文。"),
    ("继续。", "即使用户用中文提问也用英文。"),
])
def test_clarifying_a_preference_does_not_authorize_a_new_condition(tmp_path, answer, addition):
    manager, tools = _setup(tmp_path)
    prior = preference(manager, "global", "以后默认用英文回答我。")
    manager.observe_session(_session(answer, tool_text="即使用户用中文提问也用英文。"))
    result = _save_reply(tools, prior.content + addition, supersedes=prior.id)
    assert not result.ok
    assert manager.service.list_facts(statuses=None) == [prior]


@pytest.mark.parametrize(("answer", "addition"), [
    ("对", "对"),
    ("我用中文提问时不用英文", "我用中文提问时用英文"),
])
def test_unpunctuated_append_cannot_bypass_preference_evidence(tmp_path, answer, addition):
    manager, tools = _setup(tmp_path)
    prior = preference(manager, "global", "以后默认用英文回答我")
    manager.observe_session(_session(answer))
    result = _save_reply(tools, prior.content + " " + addition, supersedes=prior.id)
    assert not result.ok
    assert manager.service.list_facts(statuses=None) == [prior]


@pytest.mark.parametrize("topic", [False, True])
@pytest.mark.parametrize(("default", "displace"), [
    ("默认用中文回答。", True),
    ("每次最多两句话。", False),
    ("默认用中文回答，每次最多两句话。", False),
])
def test_new_local_reply_preference_requires_a_decision_about_global_defaults(
    tmp_path, topic, default, displace,
):
    manager, tools = _setup(tmp_path)
    common = preference(manager, "global", default)
    space = manager.enter_space("观星") if topic else "repo"
    said = "在观星话题里，回答用英文。" if topic else "在这个项目里，回答用英文。"
    manager.observe_session(_session(said))
    result = _save_reply(tools, said, space=space)
    assert not result.ok and result.data["status"] == "needs_decision"
    assert "overrides" in result.err and "separate" in result.err
    assert common.id not in str(result) and default not in str(result)
    assert manager.service.list_facts(statuses=None) == [common]

    decision = {"overrides": common.id} if displace else {"separate": True}
    saved = _save_reply(tools, said, space=space, **decision)
    assert saved.ok, saved.err
    local = manager.service.get_fact(saved.data["fact"]["id"])
    assert local.overrides == ((common.id,) if displace else ())
    assert manager.service.get_fact(common.id) == common
    block = manager.reply_instructions()
    assert said in block and (default in block) == (not displace)


def test_archived_default_neither_requires_nor_accepts_a_new_override(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回答。")
    manager.service.update_fact(old.id, actor="user", tier="archived")
    said = "只在这个项目里，用英文回答。"
    manager.observe_session(_session(said))
    bad = _save_reply(tools, said, space="repo", overrides=old.id)
    assert not bad.ok and old.content not in str(bad)
    assert _save_reply(tools, said, space="repo").ok


def test_one_off_save_does_not_ask_about_a_closed_topics_defaults(tmp_path):
    manager, tools = _setup(tmp_path)
    preference(manager, "global", "默认用中文回答。")
    hidden = manager.service.ensure_personal_space("摄影")
    prior = preference(manager, hidden.id, "回答先说结论。")
    said = "一律用英文回答。"
    manager.observe_session(_session("记到摄影话题，" + said))
    saved = _save_reply(tools, said, space=hidden.id)
    assert saved.ok and prior.id not in str(saved) and prior.content not in str(saved)


@pytest.mark.parametrize("topic", [False, True])
def test_independent_preferences_keep_format_when_language_is_overridden_and_restored(tmp_path, topic):
    manager, tools = _setup(tmp_path)
    language = "默认用中文回答。"
    formatting = "每次回答都要包含标记 MIST-47。"
    manager.observe_session(_session(language + formatting))
    first = _save_reply(tools, language)
    second = _save_reply(tools, formatting, separate=True)
    assert first.ok and second.ok
    language_id = first.data["fact"]["id"]
    format_id = second.data["fact"]["id"]
    assert language_id != format_id

    space = manager.enter_space("观鸟") if topic else "repo"
    local = "在观鸟话题里，所有问题都用英文回答。" if topic else "在这个项目里，所有问题都用英文回答。"
    manager.observe_session(_session(local))
    override = _save_reply(tools, local, space=space, overrides=language_id)
    assert override.ok, override.err
    local_id = override.data["fact"]["id"]

    def check(*, active):
        block = manager.reply_instructions()
        assert (local in block) == active and (language in block) != active
        assert block.count(formatting) == 1 and format_id in block

    check(active=True)
    manager.service.update_fact(local_id, actor="user", tier="archived")
    check(active=False)
    manager.service.update_fact(local_id, actor="user", tier="indexed")
    check(active=True)
    manager.service.forget(local_id, actor="user")
    check(active=False)


def test_a_shared_condition_cannot_be_detached_from_either_preference(tmp_path):
    manager, tools = _setup(tmp_path)
    said = "仅在代码审查时，用中文回答，每次回答都要包含标记 MIST-47。"
    manager.observe_session(_session(said))
    for clause in ("用中文回答", "每次回答都要包含标记 MIST-47。"):
        assert not _save_reply(tools, clause, separate=True).ok
    assert not manager.service.list_facts(statuses=None)
    assert _save_reply(tools, said).ok
    assert said in manager.reply_instructions()


@pytest.mark.parametrize("space", ["global", "repo"])
def test_batch_has_independent_ids_and_no_episode(tmp_path, space):
    manager, tools = _setup(tmp_path)
    parts = ["默认用中文回答。", "每次回答都要包含标记 MIST-47。"]
    manager.observe_session(_session("".join(parts)))
    service = manager.service
    before = service.generation
    args = {"kind": "preference", "subject": "user", "space": space,
                "content": parts[0], "additional_preferences": parts[1:]}
    saved = tools["memory_write"].call(args)
    assert saved.ok, saved.err
    records = saved.data["facts"]
    assert [item["content"] for item in records] == parts
    ids = [item["id"] for item in records]
    assert len(set(ids)) == len(service.changes()) == 2
    assert service.generation == before + 1
    session = _finished_turn(tmp_path, [(ToolCall("memory_write", args, "a"), saved)])
    assert turn_handled_facts(session) == tuple(ids)
    assert manager.record_episode(session, "".join(parts)) is None
    service.forget(ids[0], actor="user")
    assert parts[0] not in manager.reply_instructions() and parts[1] in manager.reply_instructions()


@pytest.mark.parametrize("message,first,rest", [
    ("默认用中文回答。每次用列表。", "默认用中文回答。", ["每次用表格。"]),
    ("仅在审查时，用中文回答。每次用列表。", "仅在审查时，用中文回答。", ["每次用列表。"]),
    ("默认用中文回答，每次用列表。", "默认用中文回答", ["每次用列表。"]),
    ("默认用中文回答。这次用列表回答。", "默认用中文回答。", ["这次用列表回答。"]),
    ("默认用中文回答。每次用列表。", "默认用中文回答。", "每次用列表。"),
])
def test_batch_refuses_unverified_or_dependent_fragments(tmp_path, message, first, rest):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session(message))
    result = _save_reply(tools, first, additional_preferences=rest)
    assert not result.ok
    assert not manager.service.list_facts(statuses=None) and not manager.service.changes()


def test_batch_rolls_back_first_insert_on_existing_second_fact(tmp_path):
    manager, tools = _setup(tmp_path)
    first, second = "默认用中文回答。", "每次回答都要包含标记 MIST-47。"
    old = preference(manager, "global", second)
    service = manager.service
    manager.observe_session(_session(first + second))
    before = service.generation
    result = _save_reply(tools, first, additional_preferences=[second], separate=True)
    assert not result.ok
    assert service.list_facts(statuses=None) == [old]
    assert len(service.changes()) == 1 and service.generation == before


@pytest.mark.parametrize("verdict,hidden", [('{"fully_displaced":true}', True),
                                            ('{"fully_displaced":false}', False), ("invalid", False)])
def test_override_review_preserves_partial_global_without_rewriting_it(tmp_path, verdict, hidden):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回答。每次用列表。")
    said = "在这个项目里，所有问题都用英文回答。"
    manager.observe_session(_session(said))
    manager.selector_llm = object()
    manager._side_query = Mock(return_value=SideQueryResult(verdict, False, "", None, 1, "mock"))
    saved = _save_reply(tools, said, space="repo", overrides=old.id)
    assert saved.ok, saved.err
    manager._side_query.assert_called_once()
    assert manager.service.get_fact(old.id) == old
    assert (old.content not in manager.reply_instructions()) == hidden
    assert old.content not in str(saved.data)


def test_override_review_rechecks_version_and_never_reviews_invalid_targets(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回答。")
    said = "在这个项目里，所有问题都用英文回答。"
    manager.observe_session(_session(said))
    manager.selector_llm = object()

    def concurrent_edit(system, user):
        manager.service.update_fact(old.id, actor="user", content="默认用法语回答。")
        return SideQueryResult('{"fully_displaced":true}', False, "", None, 1, "mock")

    manager._side_query = Mock(side_effect=concurrent_edit)
    assert not _save_reply(tools, said, space="repo", overrides="f-0123456789abcdef").ok
    manager._side_query.assert_not_called()
    assert not _save_reply(tools, said, space="repo", overrides=old.id).ok
    manager._side_query.assert_called_once()
    assert not manager.service.list_facts(space_ids=[manager.repo_space_id])


def test_batch_cannot_skip_existing_global_relation_check(tmp_path):
    manager, tools = _setup(tmp_path)
    old = preference(manager, "global", "默认用中文回答。")
    manager.observe_session(_session("默认用英文回答。每次用列表。"))
    result = _save_reply(tools, "默认用英文回答。", space="repo", additional_preferences=["每次用列表。"])
    assert not result.ok
    assert manager.service.list_facts(statuses=None) == [old]


def test_batch_checks_but_does_not_copy_generated_reason(tmp_path):
    manager, tools = _setup(tmp_path)
    first, second = "默认用中文回答。", "每次回答都要包含标记 MIST-47。"
    manager.observe_session(_session(first + second))
    options = {"additional_preferences": [second]}
    assert not _save_reply(tools, first, why=second, **options).ok
    result = _save_reply(tools, first, why="回复语言及固定标记偏好", **options)
    assert result.ok
    assert {fact.content: fact.why for fact in manager.service.list_facts()} == {first: "", second: ""}
