"""Two kinds: what to follow goes with every request, what to know waits until it is needed."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from tests.memory.helpers import make_service, write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_extraction_batches import finish, reply
from tests.memory.test_tools_and_manager import _setup
from wright.application.workspace.memory_view import change_view
from wright.domain.model.memory import GLOBAL_SPACE_ID, ChangeRecord, Fact


@pytest.mark.parametrize(("before", "now"), [
    ("preference", "rule"), ("constraint", "rule"), ("feedback", "rule"), ("fact", "reference"), ("reference", "reference"),
])
def test_what_was_saved_under_five_kinds_reads_as_two(tmp_path, before, now):
    stored = write(make_service(tmp_path), "Use uv here.").fact.to_dict()
    assert Fact.from_dict({**stored, "kind": before}).kind == now


def test_a_change_from_before_does_not_show_a_new_kind(tmp_path):
    fact = write(make_service(tmp_path), "Use uv here.", kind="rule").fact.to_dict()
    change = ChangeRecord(id=1, at="", actor="user", action="update", target_id=fact["id"], scope="global",
                          before={**fact, "kind": "constraint"}, after={**fact, "content": "Use uv."})
    assert [item["name"] for item in change_view(change)["fields"]] == ["content"]


def _look_back(tmp_path, said, *facts, answer="好的"):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=reply(*facts))
    finish(manager, session, 1, said, answer)
    manager.flush_extraction(session)
    return manager


def _candidate(content, **changes):
    return {"action": "create", "scope": "user_global", "kind": "rule", "subject": "user", "content": content,
            "source_refs": ["ev-u-same"], **changes}


def test_a_rule_said_for_everywhere_in_passing_holds_everywhere(tmp_path):
    said = "以后回答我都先给一个具体例子。"
    manager = _look_back(tmp_path, f"{said}这个函数是干什么的？", _candidate(said))
    [fact] = manager.service.list_facts()
    assert (fact.space_id, fact.content) == (GLOBAL_SPACE_ID, said)
    assert fact.content in manager.reply_instructions()


def test_a_habit_that_was_only_worked_out_stays_here_until_it_is_confirmed(tmp_path):
    manager = _look_back(tmp_path, "把这个改短一点，再短一点。", _candidate("用户喜欢简短的代码。"))
    [fact] = manager.service.list_facts()
    assert (fact.space_id, fact.origin) == (manager.repo_space_id, "agent_inferred")
    assert not fact.always_applies and fact.content not in manager.resident_block() + manager.reply_instructions()
    manager.service.confirm_fact(fact.id)
    assert fact.content in manager.reply_instructions()


@pytest.mark.parametrize("candidate", [
    _candidate("用户住在杭州。", kind="reference"),
    _candidate("用户喜欢爬山。", scope="personal"),
])
def test_the_rest_of_the_users_life_is_left_out(tmp_path, candidate):
    manager = _look_back(tmp_path, "我住在杭州，周末喜欢爬山。帮我看看这个报错。", candidate)
    assert manager.service.list_facts() == []


def test_a_one_time_request_is_no_rule(tmp_path):
    said = "这次用英文回答。"
    manager = _look_back(tmp_path, said, _candidate(said))
    assert manager.service.list_facts() == []
