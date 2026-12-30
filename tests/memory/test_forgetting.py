"""Regression tests for forgetting, including copies outside the active fact."""

import json
from unittest.mock import Mock

import pytest

from tests.memory.helpers import ScriptedSelector, episode, make_service, write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup, _snapshot
from tests.memory.test_turn_memory_pause import _runner, _turn
from wright.application.memory.extract import extract_from_snapshot
from wright.application.memory.llm_util import SideQueryResult
from wright.application.memory.recall import prepare_turn_context, reproject_facts
from wright.application.memory.service import MemoryServiceError
from wright.domain.model.tool import ToolCall, ToolResult

TEXT = "测试环境代号是青松。"


def test_forget_current_revision_erases_predecessors_and_dependent_inferences(tmp_path):
    service = make_service(tmp_path)
    first = write(service, "测试环境代号是海棠。").fact
    middle = write(service, "测试环境代号是春风。", supersedes=first.id).fact
    last = write(service, TEXT, supersedes=middle.id).fact
    derived = write(
        service, "Environment alias", actor="extractor", sources=(first.id, last.id)
    ).fact
    nested = write(
        service, "Additional inferred hint", actor="extractor", sources=(derived.id,)
    ).fact
    preserved = write(
        service,
        "Separate source",
        actor="extractor",
        sources=(last.id, "ep-independent"),
    ).fact
    independent = write(service, TEXT, space="global").fact
    removed = service.forget(last.id, reason=TEXT)
    assert removed[0] == last.id
    assert set(removed) == {first.id, middle.id, last.id, derived.id, nested.id}
    for target in removed:
        assert service.get_fact(target) is None
        for change in service.changes(target_id=target):
            assert change.before is change.after is None and not change.note
            with pytest.raises(MemoryServiceError):
                service.revert(change.id)
    assert service.get_fact(independent.id) == independent
    assert service.get_fact(preserved.id) == preserved


def test_forgetting_one_historical_id_preserves_newer_version(tmp_path):
    service = make_service(tmp_path)
    old = write(service, "Old codename").fact
    new = write(service, "New codename", supersedes=old.id).fact
    assert service.forget(old.id) == [old.id]
    assert service.get_fact(new.id) == new


def test_forget_reason_cannot_retain_forgotten_text(tmp_path):
    service = make_service(tmp_path)
    fact = write(service, TEXT).fact
    service.forget(fact.id, reason=f"请忘记{TEXT}")
    assert all(TEXT not in str(item.to_dict()) for item in service.changes())


@pytest.mark.parametrize("other_connection", [False, True])
def test_forget_drops_warm_resident_and_selected_fact(tmp_path, other_connection):
    manager, _ = _setup(tmp_path)
    service = manager.service
    old = write(service, TEXT, space=manager.repo_space_id).fact
    rule = write(service, "发布前先跑冒烟测试", space=manager.repo_space_id, kind="rule").fact
    keep = write(service, "保留其他记忆", space=manager.repo_space_id, pin=True).fact
    service.selector = selector = ScriptedSelector(facts=[old.id])
    session = _finished_turn(tmp_path)
    runner = _runner(manager, session)
    _turn(session, "测试环境代号是什么？")
    _, initial, _ = runner._build_turn_view([])
    assert TEXT in initial.fact_text
    assert rule.content in runner.context_builder.build.call_args.kwargs["system_prompt"]
    writer = make_service(tmp_path, project="") if other_connection else service
    writer.forget(old.id, actor="user")
    writer.forget(rule.id, actor="user")
    _, recall, _ = runner._build_turn_view([])
    prompt = runner.context_builder.build.call_args.kwargs["system_prompt"]
    assert keep.content in prompt and rule.content not in prompt and TEXT not in prompt + recall.fact_text
    assert len(selector.calls) == 1


def test_forget_episode_drops_same_turn_render_without_another_query(tmp_path):
    service = make_service(
        tmp_path, selector=ScriptedSelector(episodes=["ep-past", "ep-keep"])
    )
    service.save_episode(episode("ep-past", goal="Orders pagination", outcome=TEXT))
    service.save_episode(
        episode("ep-keep", goal="Orders pagination API", outcome="Use the cursor.")
    )
    context = prepare_turn_context(
        service, "Orders pagination", space_ids=["repo:proj-a"], project_id="proj-a"
    )
    assert TEXT in context.episode_text
    service.forget("ep-past")
    refreshed = reproject_facts(service, context)
    assert TEXT not in str(refreshed.to_dict())
    assert (
        refreshed.rendered_episode_ids == refreshed.selected_episode_ids == ("ep-keep",)
    )
    assert "Use the cursor" in refreshed.episode_text
    assert len(service.selector.calls) == 1


@pytest.mark.parametrize("mixed", [False, True])
def test_forget_removes_only_linked_memory_only_episode(tmp_path, mixed):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("记住" + TEXT))
    args = {"kind": "fact", "content": TEXT, "subject": "project"}
    saved = tools["memory_write"].call(args)
    actions = [(ToolCall("memory_write", args, "c"), saved)]
    if mixed:
        actions.append(
            (ToolCall("read", {"path": "README.md"}, "d"), ToolResult.success())
        )
    session = _finished_turn(tmp_path, actions)
    session.current_goal = lambda: "记住" + TEXT
    record = manager.record_episode(session, "已保存" + TEXT)
    assert record is not None
    manager.service.save_episode(
        episode("ep-independent", project=manager.current_project_id, goal=TEXT)
    )
    manager.service.forget(saved.data["fact"]["id"])
    assert (manager.service.get_episode(record.id) is not None) == mixed
    assert manager.service.get_episode("ep-independent") is not None


@pytest.mark.parametrize("during_query", [False, True])
def test_forgotten_episode_cannot_be_extracted_from_an_old_snapshot(
    tmp_path, during_query
):
    service = make_service(tmp_path)
    record = service.save_episode(episode("ep-old"))

    def answer(*_):
        if during_query:
            service.forget(record.id)
        reply = {
            "declined": [],
            "facts": [
                {
                    "action": "create",
                    "content": "Use pnpm",
                    "kind": "preference",
                    "source_refs": ["ev-u-1"],
                }
            ]
        }
        return SideQueryResult(json.dumps(reply), False, "", None, 1, "mock")

    if not during_query:
        service.forget(record.id)
    query = Mock(side_effect=answer)
    result = extract_from_snapshot(
        _snapshot(record), query=query, directory=None, service=service
    )
    assert not result.written and service.list_facts() == []
    assert query.call_count == int(during_query)


def test_forget_while_selector_is_running_drops_its_stale_selection(tmp_path):
    manager, _ = _setup(tmp_path)
    fact = write(manager.service, TEXT, space=manager.repo_space_id).fact
    other = make_service(tmp_path, project="")
    selector = ScriptedSelector(facts=[fact.id])

    def select(**args):
        choice = selector.select(**args)
        other.forget(fact.id)
        return choice

    manager.service.selector = Mock(select=select)
    session = _finished_turn(tmp_path)
    _turn(session, "测试环境代号是什么？")
    context = manager.recall_for_turn(session)
    assert len(selector.calls) == 1
    assert not context.facts and TEXT not in context.fact_text


def test_rollback_keeps_all_versions_and_audit_history(tmp_path, monkeypatch):
    service = make_service(tmp_path)
    old = write(service, TEXT).fact
    new = write(service, "测试环境代号是白桦。", supersedes=old.id).fact
    before = service.changes()
    scrub = service.store.scrub_changes

    def fail_on_old(item):
        if item == old.id:
            raise RuntimeError("cannot scrub")
        scrub(item)

    monkeypatch.setattr(service.store, "scrub_changes", fail_on_old)
    with pytest.raises(RuntimeError, match="cannot scrub"):
        service.forget(new.id)
    assert service.get_fact(old.id).superseded_by == new.id
    assert service.get_fact(new.id).is_active
    assert service.changes() == before


def test_delayed_episode_cannot_return_after_forget(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path, [(ToolCall("read", {"file": "README.md"}, "w"), ToolResult.success())])
    record = manager.record_episode(session, TEXT)
    assert record is not None
    manager.service.forget(record.id)
    manager._side_query = Mock()
    result = manager.finalize_turn(session, TEXT, extract_semantic=True)
    assert result["episode_id"] is None and not result["pending"]
    manager._side_query.assert_not_called()
    assert not manager.service.list_episodes()


def test_global_save_does_not_leave_a_project_copy(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("记住每次写邮件前先确认收件人。"))
    args = {
        "kind": "preference",
        "subject": "user",
        "content": "每次写邮件前先确认收件人。",
        "space": "global",
    }
    saved = tools["memory_write"].call(args)
    assert saved.ok
    session = _finished_turn(tmp_path, [(ToolCall("memory_write", args, "c"), saved)])
    assert manager.record_episode(session, args["content"]) is None
    assert manager.service.get_fact(saved.data["fact"]["id"]).space_id == "global"


@pytest.mark.parametrize("spaces", [
    ("repo", "repo"), ("global", "global"), ("repo", "global"), ("repo", "failed"), ("failed",),
])
def test_memory_only_writes_leave_no_unlinked_project_copy(tmp_path, spaces):
    manager, tools = _setup(tmp_path)
    parts = ["默认用中文回答。", "每次回答都要包含标记 MIST-47。"]
    message = "".join(parts[:len(spaces)])
    manager.observe_session(_session(message))
    actions = []
    ids = []
    for i, space in enumerate(spaces):
        args = {"space": "repo" if space == "failed" else space, "content": parts[i], "subject": "user",
                    "kind": "invalid" if space == "failed" else "preference", "separate": bool(i)}
        result = tools["memory_write"].call(args)
        assert result.ok == (space != "failed")
        if result.ok:
            ids.append(result.data["fact"]["id"])
        actions.append((ToolCall("memory_write", args, str(i)), result))
    session = _finished_turn(tmp_path, actions)
    session.current_goal = lambda: message
    session.message_records[0].message["content"] = message
    manager._side_query = Mock()
    manager.finalize_turn(session, message, extract_semantic=True)
    manager.flush_extraction(session)
    if ids:
        manager.service.forget(ids[0], actor="user")
    if len(ids) == 2:
        assert manager.service.get_fact(ids[1]).content == parts[1]
    assert not manager.service.list_episodes()
    manager._side_query.assert_not_called()


@pytest.mark.parametrize("work", ["read", "agent", "remaining"])
def test_two_project_writes_preserve_independent_work(tmp_path, work):
    manager, tools = _setup(tmp_path)
    parts = ["部署前先构建。", "合并需要两人批准。"]
    remaining = "服务端口是 9090。"
    message = "".join(parts) + remaining
    manager.observe_session(_session(message))
    actions = []
    for i, part in enumerate(parts):
        args = {"content": part, "subject": "project", "kind": "fact", "separate": bool(i)}
        result = tools["memory_write"].call(args)
        assert result.ok
        actions.append((ToolCall("memory_write", args, str(i)), result))
    if work == "read":
        actions.append((ToolCall("read", {"path": "README.md"}, "d"), ToolResult.success()))
    session = _finished_turn(tmp_path, actions)
    if work == "agent":
        session.control_plane.tree_summary = lambda _: [{"id": "child", "status": "completed"}]
    session.current_goal = lambda: message
    session.message_records[0].message["content"] = message
    manager._side_query = Mock(return_value=SideQueryResult('{"declined":[],"facts":[]}', False, "", None, 1, "mock"))
    manager.finalize_turn(session, message, extract_semantic=True)
    if work == "remaining":
        assert not manager.service.list_episodes()
        manager.flush_extraction(session)
        packet = manager._side_query.call_args.args[1].split("Sources (cite only ids")[1]
        assert remaining in packet and not any(text in packet for text in parts)
    else:
        assert manager.service.list_episodes()[0].goal == message


def test_deferred_multi_write_beyond_episode_tool_limit_leaves_no_project_copy(tmp_path):
    manager, tools = _setup(tmp_path)
    message = "默认用中文回答。每次用列表。"
    manager.observe_session(_session(message))
    actions = [(ToolCall("memory_search", {}, str(i)), ToolResult.success({})) for i in range(120)]
    for content in ("默认用中文回答。", "每次用列表。"):
        args = {"kind": "preference", "subject": "user", "content": content, "separate": True}
        saved = tools["memory_write"].call(args)
        assert saved.ok
        actions.append((ToolCall("call_tool", {"name": "memory_write", "arguments": args}, content), saved))
    session = _finished_turn(tmp_path, actions)
    assert manager.record_episode(session, message) is None
    assert not manager.service.list_episodes()


def test_empty_failed_write_does_not_turn_a_conversation_into_project_history(tmp_path):
    manager, _ = _setup(tmp_path)
    action = (ToolCall("memory_write", {}, "c"), ToolResult.fail("missing content"))
    assert manager.record_episode(_finished_turn(tmp_path, [action]), "未保存") is None
