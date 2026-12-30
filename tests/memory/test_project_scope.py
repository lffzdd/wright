"""Exercise model-facing access with two projects sharing one memory store."""

from unittest.mock import Mock

import pytest

from tests.memory.helpers import episode, write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup
from wright.domain.model.tool import ToolCall, ToolResult


@pytest.fixture
def projects(tmp_path):
    manager, tools = _setup(tmp_path)
    service = manager.service
    other = service.ensure_repo_space("alpha", "/work/alpha")
    fact = write(service, "灰度环境叫蓝鲸", space=other.id, pin=True).fact
    past = service.save_episode(episode("ep-other", project="alpha", goal="部署蓝鲸"))
    return manager, tools, (fact, past)


def test_other_projects_are_searched_only_when_named_or_all_are_asked_for(projects):
    manager, tools, items = projects
    manager.observe_session(_session("哪个项目的灰度环境叫蓝鲸？"))
    assert not tools["memory_search"].call({}).data["results"]
    for spaces in ("all", [items[0].space_id]):
        result = tools["memory_search"].call({"spaces": spaces})
        assert {hit["id"] for hit in result.data["results"]} == {item.id for item in items}
        assert result.data["other_projects"] == {items[0].space_id: "alpha"}
    assert "/work/alpha" not in str(tools["memory_space"].call({}).data)


def test_other_project_cannot_be_mutated_even_during_search(projects):
    manager, tools, (fact, past) = projects
    manager.observe_session(_session("跨项目搜索记忆"))
    for name, args in [
        ("memory_update", {"id": fact.id, "pin": False}),
        ("memory_write", {"space": fact.space_id, "kind": "fact", "content": "new"}),
        *(("memory_forget", {"id": item.id}) for item in (fact, past)),
    ]:
        assert not tools[name].call(args).ok
    assert manager.service.get_fact(fact.id) == fact
    assert manager.service.get_episode(past.id) == past


@pytest.mark.parametrize("action", ["search", "fact", "episode"])
def test_foreign_results_never_become_local_episodes(projects, tmp_path, action):
    manager, tools, items = projects
    manager._side_query = Mock()
    manager.observe_session(_session("跨项目搜索记忆"))
    if action == "search":
        name, args = "memory_search", {"spaces": "all"}
    else:
        name, args = (
            "memory_read",
            {"id": items[("fact", "episode").index(action)].id},
        )
    result = tools[name].call(args)
    assert result.ok and "蓝鲸" in str(result.data)
    session = _finished_turn(tmp_path, [(ToolCall(name, args, "a"), result)])
    manager.finalize_turn(session, "其他仓库叫蓝鲸", extract_semantic=True)
    assert not manager.service.list_episodes(space_ids=[manager.repo_space_id])
    manager._side_query.assert_not_called()


def test_current_project_search_still_records_an_episode(projects, tmp_path):
    manager, tools, _ = projects
    manager.observe_session(_session("当前项目怎么发布？"))
    args = {"query": "发布"}
    result = tools["memory_search"].call(args)
    assert result.ok and "other_projects" not in result.data
    session = _finished_turn(tmp_path, [
        (ToolCall("memory_search", args, "a"), result),
        (ToolCall("read", {"file": "README.md"}, "r"), ToolResult.success()),
    ])
    manager.finalize_turn(session, "当前项目没有发布记录。", extract_semantic=False)
    assert (
        len(manager.service.list_episodes(space_ids=[manager.repo_space_id]))
        == 1
    )
