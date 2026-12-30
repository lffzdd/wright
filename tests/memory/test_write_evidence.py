"""The service must reject bad proposals even if the agent confidently submits them."""

from unittest.mock import Mock

import pytest

from tests.memory.helpers import write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_extraction_batches import declining, finish
from tests.memory.test_tools_and_manager import _session, _setup
from tests.memory.test_turn_memory_pause import _turn
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.policy.memory.preferences import preference_evidence


def _stated(fact) -> str:
    """What was saved, without the ids: they are random and may hold any digits."""
    return str({key: value for key, value in fact.to_dict().items() if key not in {"id", "space_id"}})


@pytest.mark.parametrize("said,body", [
    ("部署端口用 18080。", "部署端口用 80。"),
    ("默认用日语回答。", "默认用英语回答。"),
    ("禁止启用批量发布。", "启用批量发布。"),
    ("端口是18080。", "端口是80。"),
    ("限高180厘米。", "限高180。"),
    ("这次用英文回答，仓库以后用 pnpm。", "这次用英文回答。"),
    ("Keep the build limit at 1200.", "Keep the build limit at 120."),
    ("这次临时用 9090，不要保存。", "这次临时用 9090。"),
    ("这个仓库用 pnpm。调试端口是 9090，端口不要保存。", "调试端口是 9090。"),
])
def test_creation_cannot_silently_change_values_or_archive_a_refusal(tmp_path, said, body):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session(said))
    result = tools["memory_write"].call({"content": body, "kind": "fact"})
    assert not result.ok
    assert not manager.service.list_facts(statuses=None) and not manager.service.changes()


def test_mixed_request_only_keeps_the_independent_statement(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("这个仓库用 pnpm。调试端口是 9090，端口不要保存。"))
    result = tools["memory_write"].call({
        "kind": "constraint", "content": "这个仓库用 pnpm。", "why": "调试端口是 9090", "markers": ["9090"],
    })
    assert result.ok
    saved, = manager.service.list_facts()
    assert saved.origin == "user_stated" and "9090" not in _stated(saved)


def test_temporary_prefix_does_not_hide_a_project_decision():
    assert preference_evidence("这次用英文回答，仓库以后用 pnpm。") == "仓库以后用 pnpm。"


@pytest.mark.parametrize("reported", [[], [{"turn": 1, "covers": "part"}]])
def test_extractor_cannot_cite_a_refused_clause_or_smuggle_it_in_metadata(tmp_path, reported):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    base = {"action": "create", "scope": "project", "kind": "constraint", "subject": "project",
            "source_refs": ["ev-u-same"]}
    manager._side_query = Mock(return_value=declining(
        reported, dict(base, content="这个仓库用 pnpm。", why="端口是 9090", markers=["9090"]),
        dict(base, content="调试端口是 9090。"),
    ))
    finish(manager, session, 1, "这个仓库用 pnpm。调试端口是 9090，端口不要保存。")
    assert manager.flush_extraction(session) == 1
    saved, = manager.service.list_facts()
    assert "pnpm" in saved.content and "9090" not in _stated(saved)


def test_exception_cannot_overwrite_a_default_even_if_quoted_exactly(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, "提交信息用英文写。", kind="constraint", space=manager.repo_space_id).fact
    exception = "发布分支上的提交信息用中文，其他分支照旧。"
    manager.observe_session(_session(exception))
    args = {"content": exception, "kind": "constraint", "subject": "project"}
    assert not tools["memory_write"].call(dict(args, supersedes=old.id)).ok
    assert tools["memory_write"].call(dict(args, separate=True)).ok
    assert manager.service.get_fact(old.id) == old and len(manager.service.list_facts()) == 2


def ambiguous(tmp_path):
    manager, tools = _setup(tmp_path)
    shelf, desk = [write(manager.service, text, space=manager.repo_space_id).fact
                   for text in ("书柜宽度是182厘米。", "桌子宽度为182厘米。")]
    session = _session("不是182，是180。")
    manager.observe_session(session)
    def correct(fact, value="180"):
        return tools["memory_write"].call({
            "kind": "fact", "content": fact.content.replace("182", value), "supersedes": fact.id,
        })
    first = correct(shelf)
    assert not first.ok and first.data["status"] == "needs_decision"
    assert not correct(desk).ok
    return manager, session, shelf, desk, correct


@pytest.mark.parametrize("choose_shelf", [True, False])
def test_next_turn_can_select_either_target_but_cannot_change_the_value(tmp_path, choose_shelf):
    manager, session, shelf, desk, correct = ambiguous(tmp_path)
    chosen, other = (shelf, desk) if choose_shelf else (desk, shelf)
    _turn(session, "书柜那条。" if choose_shelf else "桌子那条。")
    manager.observe_session(session)
    assert not correct(other).ok
    assert not correct(chosen, "181").ok
    result = correct(chosen)
    assert result.ok and result.data["superseded"] == chosen.id
    assert manager.service.get_fact(other.id) == other


@pytest.mark.parametrize("cause", ["rewind", "space", "revision", "forget", "cancel", "session", "pause"])
def test_confirmation_is_short_lived_and_bound_to_scope_and_versions(tmp_path, cause):
    manager, session, shelf, desk, correct = ambiguous(tmp_path)
    if cause == "rewind":
        manager.discard_turns(session, ["rewound"])
    elif cause == "space":
        manager.enter_space("旅行")
        manager.leave_space()
    elif cause == "revision":
        manager.service.update_fact(shelf.id, actor="user", tier="pinned")
    elif cause == "forget":
        manager.service.forget(desk.id, actor="user")
    elif cause == "session":
        session = _session("另一个会话。")
    else:
        _turn(session, "算了，不改了。" if cause == "cancel" else "这轮不要使用记忆。")
        manager.observe_session(session)
    _turn(session, "书柜那条。")
    manager.observe_session(session)
    assert not correct(shelf).ok
    assert manager.service.get_fact(shelf.id).is_active


@pytest.mark.parametrize("proposal", ["提交信息用中文写。", "发布分支上的提交信息用中文，其他分支照旧（提交信息用英文写）。"])
def test_proposal_cannot_erase_scope_or_merge_the_default(tmp_path, proposal):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, "提交信息用英文写。", kind="constraint", space=manager.repo_space_id).fact
    manager.observe_session(_session("发布分支上的提交信息用中文，其他分支照旧，记住。"))
    result = tools["memory_write"].call({"kind": "constraint", "content": proposal, "supersedes": old.id})
    assert not result.ok and "separate=true" in result.err
    assert manager.service.get_fact(old.id) == old


def test_ask_before_write_can_be_answered_even_without_question_mark(tmp_path):
    manager, tools = _setup(tmp_path)
    session = _finished_turn(tmp_path, [(ToolCall("ask_user", {}, "ask"), ToolResult.success({}))])
    session.message_records = _session("不是182，是180。").message_records
    shelf, desk = [write(manager.service, text, space=manager.repo_space_id).fact
                   for text in ("书柜宽度是182厘米。", "桌子宽度为182厘米。")]
    manager.observe_session(session)
    manager.finalize_turn(session, "请告诉我书柜和桌子哪一个要改为180。", extract_semantic=False)
    _turn(session, "桌子那条。")
    manager.observe_session(session)
    result = tools["memory_write"].call({
        "kind": "fact", "content": "桌子宽度为180厘米。", "supersedes": desk.id,
    })
    assert result.ok and manager.service.get_fact(shelf.id) == shelf


def test_display_limit_cannot_hide_an_ambiguous_name(tmp_path):
    manager, tools = _setup(tmp_path)
    facts = [write(manager.service, f"{name}宽度是182厘米。", space=manager.repo_space_id).fact
             for name in ["主卧书柜", "次卧书柜", "沙发", "餐桌", "电视", "衣柜", "茶几", "地毯"]]
    manager.observe_session(_session("书柜不是182，是180。"))
    for fact in facts[:2]:
        result = tools["memory_write"].call({
            "kind": "fact", "content": fact.content.replace("182", "180"), "supersedes": fact.id,
        })
        assert not result.ok and len(result.data["related"]) == 5
        assert manager.service.get_fact(fact.id) == fact


@pytest.mark.parametrize("said,body", [
    ("部署端口用 18080。", "部署端口用 80。"),
    ("默认用日语回答。", "默认用英语回答。"),
])
def test_background_cannot_archive_a_conflicting_user_quote(tmp_path, said, body):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=declining([], {
        "action": "create", "scope": "project", "kind": "constraint",
        "subject": "project", "source_refs": ["ev-u-same"], "content": body,
    }))
    finish(manager, session, 1, said)
    assert manager.flush_extraction(session) == 0
    assert not manager.service.list_facts(statuses=None)


def test_naming_two_targets_does_not_let_the_agent_choose(tmp_path):
    manager, tools = _setup(tmp_path)
    shelf, desk = [write(manager.service, text, space=manager.repo_space_id).fact
                   for text in ("书柜宽度是182厘米。", "桌子宽度为182厘米。")]
    manager.observe_session(_session("书柜和桌子有一个不是182，是180。"))
    result = tools["memory_write"].call({
        "kind": "fact", "content": "桌子宽度为180厘米。", "supersedes": desk.id,
    })
    assert not result.ok and result.data["status"] == "needs_decision"
    assert all(manager.service.get_fact(item.id) == item for item in (shelf, desk))


@pytest.mark.parametrize("restatement", ["非发布分支上的提交信息用英文写。", "非发布分支上的提交信息继续用英文写。"])
def test_background_does_not_restate_default_under_a_new_scope(tmp_path, restatement):
    manager, _ = _setup(tmp_path)
    old = write(manager.service, "提交信息用英文写。", kind="constraint", space=manager.repo_space_id).fact
    session = _finished_turn(tmp_path)
    base = {"action": "create", "scope": "project", "kind": "constraint", "subject": "project",
            "source_refs": ["ev-u-same"]}
    manager._side_query = Mock(return_value=declining(
        [], dict(base, content=restatement), dict(base, content="发布分支上的提交信息用中文。"),
    ))
    finish(manager, session, 1, "发布分支上的提交信息用中文，其他分支照旧，记住。")
    assert manager.flush_extraction(session) == 1
    assert {f.content for f in manager.service.list_facts()} == {old.content, "发布分支上的提交信息用中文。"}


def test_partial_refusal_allows_a_verbatim_retry_after_a_paraphrase(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("这个仓库以后统一用 pnpm。调试端口是 9090，端口不要保存。"))
    proposal = {"content": "这个仓库以后统一使用 pnpm。", "kind": "constraint", "subject": "project",
                "space": "repo", "why": "适用于后续仓库依赖安装、脚本和工具配置。"}
    result = tools["memory_write"].call(proposal)
    assert not result.ok and "verbatim" in result.err and "9090" not in result.err
    assert not manager.service.changes()
    result = tools["memory_write"].call({**proposal, "content": "这个仓库以后统一用 pnpm。"})
    assert result.ok
    saved, = manager.service.list_facts()
    assert (saved.tier, saved.origin, saved.why) == ("indexed", "user_stated", "")
    assert "9090" not in str(manager.service.changes())


def test_partial_refusal_without_a_traceable_boundary_cannot_authorize_a_write(tmp_path):
    manager, _ = _setup(tmp_path)
    session = _finished_turn(tmp_path)
    manager._side_query = Mock(return_value=declining([{"turn": 1, "covers": "part"}], {
        "action": "create", "scope": "project", "kind": "constraint",
        "subject": "project", "source_refs": ["ev-u-same"], "content": "端口是9090。",
    }))
    finish(manager, session, 1, "仓库用 pnpm。端口是9090。后一个只在这里提一下就行。")
    assert manager.flush_extraction(session) == 0
    assert not manager.service.changes()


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
