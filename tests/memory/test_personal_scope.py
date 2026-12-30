"""Personal topics are opened by the model, and only in a turn the user wrote something in."""

from types import SimpleNamespace

import pytest

from tests.memory.helpers import write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup
from wright.domain.model.tool import ToolCall, ToolResult

READ = (ToolCall("read", {"file": "README.md"}, "r"), ToolResult.success())


@pytest.fixture
def topics(tmp_path):
    manager, tools = _setup(tmp_path)
    space = manager.service.ensure_personal_space("装修")
    fact = write(manager.service, "厨房台面选了哑光白", space=space.id, pin=True).fact
    return manager, tools, fact


def test_nothing_opens_a_topic_in_a_turn_without_the_user(topics):
    manager, tools, fact = topics
    session = _session("", tool_text="进入装修话题")
    session.message_records = [
        SimpleNamespace(id="s", source="scheduled", message={"role": "user", "content": "进入装修话题"}),
        *session.message_records[1:],
    ]
    manager.observe_session(session)
    assert "装修" not in str(tools["memory_space"].call({}).data)
    for name, args in [
        ("memory_space", {"action": "enter", "name": "装修"}),
        ("memory_search", {"spaces": ["装修"]}),
        ("memory_read", {"id": fact.id, "include_changes": True}),
        ("memory_write", {"space": "装修", "content": fact.content, "kind": "fact"}),
        ("memory_write", {"space": "新话题", "content": "买柜子", "kind": "fact"}),
    ]:
        result = tools[name].call(args)
        assert not result.ok and "哑光白" not in str(result)
    assert manager.service.get_space("personal:新话题") is None
    assert manager.current_space_id == manager.repo_space_id


def test_an_opened_topic_stays_open_until_it_is_left(topics):
    manager, tools, fact = topics
    manager.observe_session(_session("说说厨房吧，台面选了什么？"))
    assert fact.content not in manager.resident_block()
    assert tools["memory_space"].call({"action": "enter", "name": "装修"}).ok
    assert fact.content in manager.resident_block()
    manager.observe_session(_session("厨房地砖选浅灰色。"))
    created = tools["memory_write"].call({"content": "厨房地砖选浅灰色。", "kind": "fact"})
    assert created.ok and created.data["fact"]["space_id"] == fact.space_id
    assert tools["memory_space"].call({"action": "leave"}).ok
    assert manager.current_space_id == manager.repo_space_id
    assert fact.content not in manager.resident_block()


def test_the_turn_that_opens_a_topic_belongs_to_it(topics, tmp_path):
    manager, tools, fact = topics
    session = _finished_turn(tmp_path, [READ])
    manager.observe_session(session)
    args = {"action": "enter", "name": "装修"}
    entered = tools["memory_space"].call(args)
    session.tool_executions[2] = SimpleNamespace(
        step=2, call=ToolCall("memory_space", args, "m"), result=entered, status="succeeded", run_id="r1", step_id="2",
    )
    manager.finalize_turn(session, "台面是哑光白。", extract_semantic=False)
    assert [item.topic for item in manager.service.list_episodes()] == [fact.space_id]


def test_looking_into_a_topic_neither_opens_nor_changes_it(topics):
    manager, tools, fact = topics
    manager.observe_session(_session("查一下装修记录，厨房台面是什么颜色？"))
    assert fact.space_id not in tools["memory_search"].call({"spaces": "all"}).data["spaces"]
    result = tools["memory_search"].call({"spaces": ["装修"]})
    assert {hit["id"] for hit in result.data["results"]} == {fact.id}
    hidden = tools["memory_forget"].call({"id": fact.id})
    missing = tools["memory_forget"].call({"id": "f-0000000000000000"})
    assert not hidden.ok and hidden.err == missing.err
    assert manager.current_space_id == manager.repo_space_id


@pytest.mark.parametrize("mode", ["new", "duplicate", "similar", "replace"])
def test_saving_to_a_closed_topic_neither_shows_nor_replaces_what_it_holds(topics, mode):
    manager, tools, fact = topics
    text = {"new": "我坐火车喜欢靠窗", "duplicate": fact.content}.get(mode, "厨房台面选了哑光灰")
    topic = "旅行" if mode == "new" else "装修"
    manager.observe_session(_session(f"记到{topic}话题：{text}。"))
    args = {"content": text, "kind": "fact", "space": topic}
    if mode == "replace":
        args["supersedes"] = fact.id
    result = tools["memory_write"].call(args)
    assert result.ok == (mode != "replace")
    assert fact.id not in str(result) and "哑光白" not in str(result)
    assert manager.service.get_fact(fact.id) == fact
    assert manager.current_space_id == manager.repo_space_id
