"""Session-sized batches reuse persisted evidence, never a later transcript."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.memory.helpers import episode
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup
from wright.application.composition.memory_assembly import assemble_memory_manager
from wright.application.memory.dto import WriteRequest
from wright.application.memory.extract import EXTRACT_SYSTEM_PROMPT
from wright.application.memory.llm_util import SideQueryResult
from wright.domain.model.memory import parse_locator
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.policy.memory import ExtractPolicy, ExtractSignal
from wright.infrastructure.persistence.session.codec import (
    _deserialize_extract_receipts,
)


def reply(*facts):
    return SideQueryResult(json.dumps({"declined": [], "facts": facts}), False, "", None, 1, "mock")


def finish(manager, session, number, text, answer="收到"):
    root = f"r{number}"
    session.active_run = lambda: SimpleNamespace(run_id=root, root_run_id=root, status="completed", error="")
    session.agent_root_turn_id = f"t{number}"
    session.message_records = _session(text).message_records
    session.message_records[0].id = "same"
    session.message_records.append(SimpleNamespace(id="a", source="assistant", message={"role": "assistant", "content": answer}))
    session.current_goal = lambda: text
    session.turns = [SimpleNamespace(step=1, route="final", message_id="a", step_id="s", run_id=root, verification=None, usage=None)]
    session.step_count = 1
    return manager.finalize_turn(session, answer, extract_semantic=True)


@pytest.mark.parametrize("text", ["这个仓库的测试统一用 uv run pytest。", "我喜欢先看示例再看原理。", "好的", "On utilise pnpm ici."])
def test_no_magic_phrase_required(text):
    assert ExtractPolicy().decide([ExtractSignal("u", "user_statement", text)]).should_extract


def test_window_carries_short_confirmation_and_resolves_each_original_source(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply({
        "action": "create", "scope": "project", "kind": "constraint", "subject": "project", "content": "这个仓库统一使用 pnpm。",
        "source_refs": ["t1:ev-a-a", "t2:ev-u-same", "t3:ev-u-same"],
    }))
    finish(manager, session, 1, "npm 在这里老是出错。", "那统一用 pnpm？")
    finish(manager, session, 2, "好的", "别的项目也改吗？")
    finish(manager, session, 3, "只改这个仓库。")
    manager._side_query.assert_not_called()
    session.message_records = _session("unrelated new transcript").message_records
    assert manager.flush_extraction(session) == 1
    packet = manager._side_query.call_args.args[1]
    assert "unrelated new transcript" not in packet
    assert packet.index("那统一用 pnpm") < packet.index("好的") < packet.index("只改这个仓库")
    [fact] = manager.service.list_facts()
    assert fact.origin == "agent_inferred" and fact.tier == "archived"
    assert set(fact.sources[:3]) == {"ep-r1", "ep-r2", "ep-r3"}
    assert [(s.root_run_id, s.local_id) for s in map(parse_locator, fact.sources[3:])] == [
        ("r1", "ev-a-a"), ("r2", "ev-u-same"), ("r3", "ev-u-same"),
    ]
    assert manager.flush_extraction(session) == 0
    finish(manager, session, 3, "只改这个仓库。")
    manager.flush_extraction(session)
    manager._side_query.assert_called_once()
    assert sum(r["written"] for r in session.semantic_extract_receipts.values()) == 1


def test_batch_size_and_idle_deadline(tmp_path, monkeypatch):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply())
    now = [0]
    monkeypatch.setattr("wright.application.memory.manager.time.monotonic", lambda: now[0])
    for number in range(1, 5):
        finish(manager, session, number, f"本项目的约定 {number}")
        now[0] += 10
        assert manager.extraction_delay() == 110
    manager._side_query.assert_not_called()
    finish(manager, session, 5, "最后一条约定")
    manager._side_query.assert_called_once()
    assert manager.extraction_delay() is None
    assert len(manager.meter.extractions) == 1
    assert {v["status"] for v in session.semantic_extract_receipts.values()} == {"empty"}


def test_token_threshold_and_receipt_recovery(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply())
    finish(manager, session, 1, "约定使用 uv 运行测试。")
    assert session.semantic_extract_receipts["r1"]["status"] == "queued"
    resumed = assemble_memory_manager(None, directory=tmp_path / "memory")
    resumed.bind_project(session.project_root)
    resumed._side_query = Mock(return_value=reply())
    resumed.recover_pending(session)
    resumed.extract_policy = ExtractPolicy(max_tokens=10)
    finish(resumed, session, 2, "安装依赖也用 uv。")
    packet = resumed._side_query.call_args.args[1]
    assert "运行测试" in packet and "安装依赖" in packet
    resumed.recover_pending(session)
    resumed.flush_extraction(session)
    resumed._side_query.assert_called_once()


def test_forgotten_sources_are_gone_and_a_topic_is_read_apart_from_the_project(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path, [(ToolCall("read", {"file": "README.md"}, "w"), ToolResult.success())])  # a turn that did work is stored
    manager._side_query = Mock(return_value=reply())
    saved = finish(manager, session, 1, "以前的项目代号 Pine")
    manager.service.forget(saved["episode_id"])
    manager.enter_space("旅行")
    finish(manager, session, 2, "我的行程在上海")
    manager.leave_space()
    finish(manager, session, 3, "项目统一用 uv。")
    manager.flush_extraction(session)
    # The topic's words are read, and only for the topic: on their own, never beside the project's.
    topic, project = (call.args[1] for call in manager._side_query.call_args_list)
    assert "上海" in topic and "Pine" not in topic and "uv" not in topic
    assert "Pine" not in project and "上海" not in project and "项目统一用 uv" in project


def declining(declined, *facts):
    return SideQueryResult(json.dumps({"declined": declined, "facts": facts}), False, "", None, 1, "mock")


RULE = {"action": "create", "scope": "project", "kind": "constraint", "subject": "project",
        "content": "新志愿者首次排班只排上午两小时。", "source_refs": ["t1:ev-u-same"]}


def test_request_not_to_save_reaches_the_model_and_whole_turn_refusal_is_enforced(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    # The model says turn 1 is declined in full but still proposes a fact citing it.
    manager._side_query = Mock(return_value=declining([{"turn": 1, "covers": "all"}], RULE))
    finish(manager, session, 1, "新志愿者首次排班只排上午两小时。这些都不用记。")
    finish(manager, session, 2, "好的")
    assert manager.flush_extraction(session) == 0
    assert "这些都不用记" in manager._side_query.call_args.args[1]
    assert manager.service.list_facts() == []


def test_later_turn_can_decline_an_earlier_one(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=declining(
        [{"turn": 1, "covers": "all"}, {"turn": 2, "covers": "all"}], RULE,
    ))
    finish(manager, session, 1, "新志愿者首次排班只排上午两小时。")
    finish(manager, session, 2, "刚才那条别记。")
    assert manager.flush_extraction(session) == 0


def test_partial_refusal_keeps_the_rest_of_the_turn(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=declining([{"turn": 1, "covers": "part"}], RULE))
    finish(manager, session, 1, "新志愿者首次排班只排上午两小时。我明天要去看牙医，不用记。")
    finish(manager, session, 2, "好的")
    assert manager.flush_extraction(session) == 1


@pytest.mark.parametrize("declined", [None, "none", [{"turn": 3, "covers": "all"}], [{"turn": 1, "covers": "some"}],
                                      [{"turn": True, "covers": "all"}], ["t1"]])
def test_missing_or_malformed_refusal_answer_writes_nothing(tmp_path, declined):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    payload = {"facts": [RULE]} if declined is None else {"declined": declined, "facts": [RULE]}
    manager._side_query = Mock(return_value=SideQueryResult(json.dumps(payload), False, "", None, 1, "mock"))
    finish(manager, session, 1, "新志愿者首次排班只排上午两小时。")
    finish(manager, session, 2, "好的")
    assert manager.flush_extraction(session) == 0
    assert manager.service.list_facts() == []


@pytest.mark.parametrize("intervention", ["", "pwd", "start-db"])
def test_unverified_retry_cannot_be_written_as_a_recovery(tmp_path, intervention):
    manager, _ = _setup(tmp_path)
    actions = [
        (ToolCall("shell", {"command": "pytest orders"}, "fail"), ToolResult.fail("timeout")),
    ]
    if intervention:
        actions.append((ToolCall("shell", {"command": intervention}, "fix"), ToolResult.success()))
    actions.append((ToolCall("shell", {"command": "pytest orders"}, "pass"), ToolResult.success()))
    session = _finished_turn(tmp_path, actions)
    session.message_records[0].id = "m1"
    manager._side_query = Mock(return_value=reply({
        "action": "create", "scope": "project", "kind": "fact", "subject": "project", "content": "Start the DB for order tests.",
        "source_refs": ["ev-u-m1", *[f"ev-t-{call.id}" for call, _ in actions]],
    }))
    manager.finalize_turn(session, "done", extract_semantic=True)
    assert manager.flush_extraction(session) == int(intervention == "start-db")
    asked = [call.args[0] for call in manager._side_query.call_args_list]
    assert asked.count(EXTRACT_SYSTEM_PROMPT) == 1


def test_long_tool_history_does_not_hide_later_user_statements(tmp_path):
    manager, _ = _setup(tmp_path)
    actions = [(ToolCall("shell", {"command": "a" * 395}, f"c{i}"), ToolResult.success()) for i in range(25)]
    session = _finished_turn(tmp_path, actions)
    session.message_records[0].id = "m1"
    manager._side_query = Mock(return_value=reply())
    manager.finalize_turn(session, "done", extract_semantic=True)
    session.tool_executions = {}
    finish(manager, session, 2, "Final decision about order tests")
    manager.flush_extraction(session)
    assert "Final decision about order tests" in manager._side_query.call_args.args[1]


@pytest.mark.parametrize("switch_topic", [False, True])
def test_forget_cancels_pending_reextraction_of_old_content(tmp_path, switch_topic):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply())
    finish(manager, session, 1, "本项目的内部代号为 Pine。")
    actions = []
    if switch_topic:
        actions.append((ToolCall("memory_space", {"action": "leave"}, "leave"), ToolResult.success()))
    actions.append((ToolCall("memory_forget", {"id": "f-old"}, "forget"), ToolResult.success()))
    session.tool_executions = _finished_turn(tmp_path, actions).tool_executions
    finish(manager, session, 2, "忘记项目代号。")
    manager.flush_extraction(session)
    manager._side_query.assert_not_called()


def test_long_session_restores_queued_receipts_in_order():
    receipts = {f"r{i}": {"status": "empty"} for i in range(201)}
    receipts["r0"]["status"] = "queued"
    receipts.update({"r201": {"status": "queued"}, "r202": {"status": "queued"}})
    restored = _deserialize_extract_receipts(receipts)
    assert len(restored) == 200
    assert [key for key, item in restored.items() if item["status"] == "queued"] == ["r0", "r201", "r202"]


def test_unreadable_source_does_not_send_evidence_or_break_session(tmp_path, monkeypatch):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply())
    finish(manager, session, 1, "旧的项目代号为 Pine。")
    monkeypatch.setattr(manager.service, "was_forgotten", Mock(side_effect=OSError()))
    assert manager.flush_extraction(session) == 0
    manager._side_query.assert_not_called()
    assert manager.extraction_delay() is None
    assert session.semantic_extract_receipts["r1"]["status"] == "failed"


def test_late_background_completion_preserves_original_turn_order(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path, [(ToolCall("read", {"file": "README.md"}, "w"), ToolResult.success())])  # a turn that did work is stored
    manager._side_query = Mock(return_value=reply())
    session.control_plane.tree = lambda _: [{"status": "running"}]
    assert finish(manager, session, 1, "第一条约定")["pending"]
    session.control_plane.tree = lambda _: []
    finish(manager, session, 2, "修改第一条")
    manager.settle_previous_turn(session, root_turn_id="t1")
    manager.flush_extraction(session)
    packet = manager._side_query.call_args.args[1]
    assert packet.index("第一条约定") < packet.index("修改第一条")


def test_forget_also_cancels_extraction_waiting_for_background_work(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path, [(ToolCall("read", {"file": "README.md"}, "w"), ToolResult.success())])  # a turn that did work is stored
    manager._side_query = Mock(return_value=reply())
    session.control_plane.tree = lambda _: [{"status": "running"}]
    assert finish(manager, session, 1, "项目代号为 Pine。")["pending"]
    session.control_plane.tree = lambda _: []
    session.tool_executions = _finished_turn(tmp_path, [
        (ToolCall("memory_forget", {"id": "f-old"}, "forget"), ToolResult.success())
    ]).tool_executions
    finish(manager, session, 2, "忘记项目代号。")
    manager.settle_previous_turn(session, root_turn_id="t1")
    manager.flush_extraction(session)
    manager._side_query.assert_not_called()


def test_conversation_turn_is_not_stored_but_reaches_the_extractor(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply())
    for number, text in enumerate(["你好呀", "以后发布说明按用户影响排序。", "谢谢"], 1):
        assert finish(manager, session, number, text)["episode_id"] is None
    assert manager.service.list_episodes() == []
    manager.flush_extraction(session)
    packet = manager._side_query.call_args.args[1]
    assert "按用户影响排序" in packet and "你好呀" in packet


def test_conversation_turn_is_restored_from_its_checkpointed_receipt(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    finish(manager, session, 1, "以后发布说明按用户影响排序。")
    receipts = _deserialize_extract_receipts(json.loads(json.dumps(session.semantic_extract_receipts)))
    assert receipts["r1"]["episode"]["goal"] == "以后发布说明按用户影响排序。"
    session.semantic_extract_receipts = receipts
    resumed = assemble_memory_manager(None, directory=tmp_path / "memory")
    resumed.bind_project(session.project_root)
    resumed._side_query = Mock(return_value=reply())
    resumed.recover_pending(session)
    resumed.flush_extraction(session)
    assert "按用户影响排序" in resumed._side_query.call_args.args[1]
    assert "episode" not in session.semantic_extract_receipts["r1"]


def test_checkpoint_keeps_the_facts_the_agent_already_saved():
    receipts = {"r1": {"status": "queued", "reason_codes": [], "written": 0, "root_run_id": "r1",
                       "handled_facts": ["f-1"], "episode": {"id": "broken"}},
                "r2": {"status": "succeeded", "reason_codes": [], "written": 1, "handled_facts": ["f-2"]}}
    restored = _deserialize_extract_receipts(receipts)
    assert restored["r1"]["handled_facts"] == ["f-1"] and "episode" not in restored["r1"]
    assert "handled_facts" not in restored["r2"]


def test_rewound_turns_lose_their_episodes_and_queued_extraction_but_keep_facts(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path, [(ToolCall("read", {"file": "README.md"}, "w"), ToolResult.success())])
    manager._side_query = Mock(return_value=reply())
    kept = finish(manager, session, 1, "第一轮")["episode_id"]
    dropped = finish(manager, session, 2, "第二轮")["episode_id"]
    fact = manager.service.write_fact(WriteRequest(content="Uses uv", kind="fact", space_id=manager.repo_space_id,
                                                   actor="extractor", sources=(dropped,))).fact
    other = episode("ep-r3", project=manager.current_project_id, session_id="another")
    manager.service.save_episode(other)

    assert manager.discard_turns(session, ["r2", "r3"]) == [dropped]
    assert {item.id for item in manager.service.list_episodes()} == {kept, other.id}
    assert manager.service.get_fact(fact.id).is_active
    manager.flush_extraction(session)
    assert "第二轮" not in manager._side_query.call_args.args[1]
