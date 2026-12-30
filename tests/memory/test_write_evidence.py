"""The service must reject bad proposals even if the agent confidently submits them."""

from unittest.mock import Mock

import pytest

from tests.memory.helpers import write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_extraction_batches import declining, finish
from tests.memory.test_tools_and_manager import _session, _setup


@pytest.mark.parametrize("mode", ["create", "supersede", "separate"])
def test_write_cannot_report_success_when_only_the_reason_changed(tmp_path, mode):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, "提交信息用英文写", kind="constraint", space=manager.repo_space_id).fact
    manager.observe_session(_session("发布分支上的提交信息用中文，其他分支照旧，记住。"))
    result = tools["memory_write"].call({
        "kind": "constraint", "subject": "project", "space": "repo",
        **({"supersedes": old.id} if mode == "supersede" else {"separate": mode == "separate"}),
        "content": old.content, "why": "适用于非发布分支；发布分支的提交信息用中文。",
    })
    assert not result.ok and "separate=true" in result.err
    assert manager.service.get_fact(old.id) == old
    assert len(manager.service.changes()) == 1
    retry = tools["memory_write"].call({
        "kind": "constraint", "subject": "project", "space": "repo", "separate": True,
        "content": "发布分支上的提交信息用中文。",
    })
    assert retry.ok and len(manager.service.list_facts()) == 2


def test_background_can_keep_an_explicitly_scoped_statement_with_shared_words(tmp_path):
    manager, _ = _setup(tmp_path)
    write(manager.service, "用英文写。", kind="constraint", space=manager.repo_space_id)
    session = _finished_turn(tmp_path)
    rule = "翻译任务的注释也用英文写。"
    manager._side_query = Mock(return_value=declining([], {
        "action": "create", "scope": "project", "kind": "constraint",
        "subject": "project", "source_refs": ["ev-u-same"], "content": rule,
    }))
    finish(manager, session, 1, rule)
    assert manager.flush_extraction(session) == 1
    assert {f.content for f in manager.service.list_facts()} == {"用英文写。", rule}
