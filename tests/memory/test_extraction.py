"""Replay the same failure and recovery signals as the live memory cases."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.memory.helpers import episode, write
from tests.memory.test_tools_and_manager import _session, _setup, _snapshot
from wright.application.memory.extract import extract_from_snapshot
from wright.application.memory.llm_util import SideQueryResult
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.policy.memory import ExtractPolicy, ExtractSignal

CASES = {case["id"]: case for case in json.loads(Path(__file__).with_name("behavior_cases.json").read_text(encoding="utf-8"))}


@pytest.mark.parametrize("case_id", ["M41", "M42", "M43", "M44", "M45"])
def test_extraction_gate(case_id):
    case = CASES[case_id]
    signals = [ExtractSignal("user", "user_statement", text=case["user"])]
    for i, item in enumerate(case["trace"]):
        signals.append(ExtractSignal(str(i), "tool_observation", command=item["command"], ok=item["ok"]))
    decision = ExtractPolicy().decide(signals)
    assert decision.should_extract is case["expect"].get("extract", False)
    assert "user" in decision.source_refs


def test_extractor_sees_user_fact_as_read_only(tmp_path):
    manager, _ = _setup(tmp_path)
    service = manager.service
    old = write(service, "Use npm", space=manager.repo_space_id, pin=True).fact
    other = write(service, "Use staging", space=manager.repo_space_id, actor="extractor").fact
    reply = {"declined": [], "facts": [{"action": "supersede", "scope": "project", "kind": "constraint", "content": "Use pnpm",
                        "supersedes": old.id, "source_refs": ["ev-u-1"]}]}
    query = Mock(return_value=SideQueryResult(json.dumps(reply), False, "", None, 1, "mock"))
    snapshot = _snapshot(episode("ep-test", project=manager.current_project_id))
    result = extract_from_snapshot(snapshot, query=query, directory=None, service=service)
    replaceable, readonly = query.call_args.args[1].split("Read-only")
    assert old.id not in replaceable and old.id in readonly and other.id in replaceable
    assert result.reason_codes == ("fact_not_in_manifest",)
    assert service.get_fact(old.id) == old


def _finished_turn(tmp_path, executions=()):
    user = "记住，厨房台面是哑光白色。"
    session = _session(user)
    session.session_id = "s1"
    session.agent_root_turn_id = "t1"
    session.project_root = tmp_path / "proj"
    session.active_run = lambda: SimpleNamespace(run_id="r1", root_run_id="r1", status="completed", error="")
    session.current_goal = lambda: user
    session.plan_manager = SimpleNamespace(snapshot=dict)
    session.control_plane = SimpleNamespace(tree=lambda _: [], tree_summary=lambda _: [])
    session.tool_executions = {
        i: SimpleNamespace(step=i, call=call, result=result, status="succeeded" if result.ok else "failed",
                           run_id="r1", step_id=str(i))
        for i, (call, result) in enumerate(executions, 1)
    }
    session.step_count = len(executions)
    session.pending_episode_finalizes = []
    return session


@pytest.mark.parametrize("scenario", ["entered", "left", "explicit", "read"])
def test_personal_turn_never_becomes_project_episode_or_fact(tmp_path, scenario):
    manager, tools = _setup(tmp_path)
    manager._side_query = Mock()
    if scenario == "entered":
        manager.enter_space("装修")
        actions = []
    elif scenario == "left":
        manager.enter_space("装修")
        manager.observe_session(_session("退出当前话题。"))
        args = {"action": "leave"}
        actions = [(ToolCall("call_tool", {"name": "memory_space", "arguments": args}, "a"),
                    tools["memory_space"].call(args))]
    else:
        manager.observe_session(_session("记到装修话题，厨房台面是哑光白色。"))
        args = {"space": "装修", "content": "厨房台面是哑光白色", "kind": "fact"}
        result = tools["memory_write"].call(args)
        actions = [(ToolCall("memory_write", args, "a"), result)]
        if scenario == "read":
            manager.observe_session(_session("查一下装修记录，台面什么颜色？"))
            args = {"id": result.data["fact"]["id"]}
            actions = [(ToolCall("memory_read", args, "b"), tools["memory_read"].call(args))]
    assert all(result.ok for _, result in actions)
    session = _finished_turn(tmp_path, actions)
    manager.finalize_turn(session, "知道了，厨房台面是哑光白色。", extract_semantic=True)
    assert manager.service.list_episodes() == []
    assert not session.pending_episode_finalizes
    manager.flush_extraction(session)
    manager._side_query.assert_not_called()


@pytest.mark.parametrize("name", ["memory_write", "memory_update"])
def test_successful_fact_operation_skips_reextraction_but_keeps_episode(tmp_path, name):
    manager, _ = _setup(tmp_path)
    manager._side_query = Mock()
    session = _finished_turn(tmp_path, [(ToolCall(name, {}, "c"), ToolResult.success({}))])
    manager.finalize_turn(session, "已处理", extract_semantic=True)
    assert len(manager.service.list_episodes()) == 1
    manager.flush_extraction(session)
    manager._side_query.assert_not_called()


def test_explicit_project_write_inside_personal_space(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.enter_space("装修")
    result = tools["memory_write"].call({"content": "Requires two reviewers", "space": "repo", "kind": "constraint"})
    assert result.ok and result.data["fact"]["space_id"] == manager.repo_space_id
    assert manager.current_space_id == "personal:装修"


@pytest.mark.parametrize("case_id", ["M06", "M11", "M21", "M22", "M23", "M45"])
def test_value_and_requests_not_to_save_are_left_to_the_model(case_id):
    # M21 asks not to save; the extractor reports that and the save path enforces it.
    case = CASES[case_id]
    signal = ExtractSignal("ev-u", "user_statement", text=case["user"])
    assert ExtractPolicy().decide([signal]).should_extract


def test_no_reextraction_after_deferred_update_at_end_of_long_turn(tmp_path):
    manager, _ = _setup(tmp_path)
    manager._side_query = Mock()
    actions = [(ToolCall("read", {"path": "foo"}, str(i)), ToolResult.success()) for i in range(101)]
    actions.append((ToolCall("call_tool", {"name": "memory_update", "arguments": {}}, "last"), ToolResult.success()))
    session = _finished_turn(tmp_path, actions)
    manager.finalize_turn(session, "已处理", extract_semantic=True)
    manager.flush_extraction(session)
    manager._side_query.assert_not_called()


def test_failed_project_write_does_not_count_as_success(tmp_path):
    manager, _ = _setup(tmp_path)
    manager._side_query = Mock(return_value=SideQueryResult('{"declined":[],"facts":[]}', False, "", None, 1, "mock"))
    session = _finished_turn(tmp_path, [(ToolCall("memory_write", {}, "c"), ToolResult.fail("invalid kind"))])
    manager.finalize_turn(session, "未保存", extract_semantic=True)
    manager.flush_extraction(session)
    manager._side_query.assert_called_once()


@pytest.mark.parametrize("pending", [False, True])
def test_forget_confirmation_cannot_reintroduce_deleted_text_in_project_episode(tmp_path, pending):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, "The test environment is named Pine.", space=manager.repo_space_id).fact
    args = {"id": old.id}
    result = tools["memory_forget"].call(args)
    assert result.ok
    session = _finished_turn(tmp_path, [(ToolCall("memory_forget", args, "c"), result)])
    if pending:
        session.control_plane.tree = lambda _: [{"status": "running"}]
    manager.finalize_turn(session, f"Deleted: {old.content}", extract_semantic=True)
    assert session.pending_episode_finalizes == []
    assert manager.service.list_episodes() == []


def _partial_write(tmp_path, manager, tools):
    args = {"content": "厨房台面是哑光白色。", "kind": "fact", "subject": "project"}
    result = tools["memory_write"].call(args)
    assert result.ok
    return _finished_turn(tmp_path, [(ToolCall("memory_write", args, "c"), result)]), result.data["fact"]["id"]


def test_agent_write_leaves_rest_of_turn_to_extractor(tmp_path):
    manager, tools = _setup(tmp_path)
    manager._side_query = Mock(return_value=SideQueryResult('{"declined":[],"facts":[]}', False, "", None, 1, "mock"))
    session, fact_id = _partial_write(tmp_path, manager, tools)
    manager.finalize_turn(session, "已记下", extract_semantic=True)
    manager.flush_extraction(session)
    packet = manager._side_query.call_args.args[1]
    replaceable, rest = packet.split("Already saved by the agent")
    assert fact_id not in replaceable and fact_id in rest.split("Read-only")[0]


def test_restored_batch_keeps_agent_saved_facts(tmp_path):
    manager, tools = _setup(tmp_path)
    manager._side_query = Mock(return_value=SideQueryResult('{"declined":[],"facts":[]}', False, "", None, 1, "mock"))
    session, fact_id = _partial_write(tmp_path, manager, tools)
    manager.finalize_turn(session, "已记下", extract_semantic=True)
    [receipt] = session.semantic_extract_receipts.values()
    assert receipt["handled_facts"] == [fact_id]
    manager._batch.clear()
    manager._restore_batch(session)
    [turn] = manager._batch.values()
    assert turn.handled_facts == (fact_id,)


def test_saved_tool_log_without_ids_still_skips():
    snapshot = _snapshot(episode("ep-test"))
    snapshot["episode"]["tools"] = [{"name": "memory_write", "ok": True}]
    service = Mock(was_forgotten=Mock(return_value=False))
    result = extract_from_snapshot(snapshot, query=Mock(), directory=None, service=service)
    assert result.reason_codes == ("fact_already_handled",)


def test_a_rule_proposed_for_the_instructions_is_not_kept_as_well():
    snapshot = _snapshot(episode("ep-test"))
    snapshot["episode"]["tools"] = [{"name": "suggest_instructions", "ok": True}]
    service = Mock(was_forgotten=Mock(return_value=False))
    result = extract_from_snapshot(snapshot, query=Mock(), directory=None, service=service)
    assert result.reason_codes == ("proposed_as_instruction",)


def _reply(*facts):
    return Mock(return_value=SideQueryResult(json.dumps({"declined": [], "facts": list(facts)}), False, "", None, 1, "mock"))


def _candidate(scope, content="Use Ninja for builds."):
    item = {"action": "create", "kind": "constraint", "subject": "project", "content": content, "source_refs": ["ev-u-1"]}
    return item if scope is None else {**item, "scope": scope}


@pytest.mark.parametrize("scope", ["user_global", "personal", "other_party"])
def test_out_of_scope_candidates_are_declined_without_failing(tmp_path, scope):
    manager, _ = _setup(tmp_path)
    snapshot = _snapshot(episode("ep-test", project=manager.current_project_id))
    result = extract_from_snapshot(snapshot, query=_reply(_candidate(scope)), directory=None, service=manager.service)
    assert (result.status, result.written) == ("empty", 0)
    assert result.reason_codes == (f"out_of_scope:{scope}",)
    assert manager.service.list_facts(space_ids=[manager.repo_space_id]) == []


@pytest.mark.parametrize("scope", [None, "global", ""])
def test_missing_or_unknown_scope_is_rejected(tmp_path, scope):
    manager, _ = _setup(tmp_path)
    snapshot = _snapshot(episode("ep-test", project=manager.current_project_id))
    result = extract_from_snapshot(snapshot, query=_reply(_candidate(scope)), directory=None, service=manager.service)
    assert (result.status, result.reason_codes) == ("invalid", ("invalid_scope",))


def test_project_candidate_is_kept_beside_a_declined_one(tmp_path):
    manager, _ = _setup(tmp_path)
    snapshot = _snapshot(episode("ep-test", project=manager.current_project_id))
    query = _reply(_candidate("user_global", "The user uses Make."), _candidate("project"))
    result = extract_from_snapshot(snapshot, query=query, directory=None, service=manager.service)
    assert (result.status, result.written) == ("succeeded", 1)
    [fact] = manager.service.list_facts(space_ids=[manager.repo_space_id])
    assert fact.content == "Use Ninja for builds."


def test_extractor_sees_what_an_agent_replacement_retired(tmp_path):
    manager, tools = _setup(tmp_path)
    manager._side_query = Mock(return_value=SideQueryResult('{"declined":[],"facts":[]}', False, "", None, 1, "mock"))
    old = write(manager.service, "生产部署使用旧版发布脚本。", space=manager.repo_space_id, kind="constraint").fact
    manager.observe_session(_session("纠正一下，之前的部署方式已经废弃了，今后生产发布只走流水线。"))
    args = {"content": "今后生产发布只走流水线。", "kind": "constraint", "subject": "project", "supersedes": old.id}
    result = tools["memory_write"].call(args)
    assert result.ok, result.err
    session = _finished_turn(tmp_path, [(ToolCall("memory_write", args, "c"), result)])
    manager.finalize_turn(session, "已更新", extract_semantic=True)
    manager.flush_extraction(session)
    handled = manager._side_query.call_args.args[1].split("Already saved by the agent")[1].split("Read-only")[0]
    assert "生产发布只走流水线" in handled and "replaces: 生产部署使用旧版发布脚本" in handled
