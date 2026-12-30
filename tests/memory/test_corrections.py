"""A replacement of a user's fact needs the user's words for what it changes, nothing more."""

import pytest

from tests.memory.helpers import write
from tests.memory.test_extraction import _finished_turn
from tests.memory.test_tools_and_manager import _session, _setup
from tests.memory.test_turn_memory_pause import _runner, _turn

OLD = "客厅书柜净宽是182厘米。"
NEW = "客厅书柜净宽是180厘米。"
CHANGE = "不是 182，是 180。"


def test_correction_replaces_only_the_number_and_refreshes_resident(tmp_path):
    manager, tools = _setup(tmp_path)
    service = manager.service
    topic = manager.enter_space("装修")
    old = write(
        service, OLD, space=topic, subject="user", pin=True, markers=("WoodRoom",)
    ).fact
    hidden = write(service, OLD, space=service.ensure_personal_space("办公室").id).fact
    session = _finished_turn(tmp_path)
    runner = _runner(manager, session)
    _turn(session, CHANGE)
    runner._build_turn_view([])
    assert OLD in runner.context_builder.build.call_args.kwargs["system_prompt"]

    result = tools["memory_write"].call(
        {
            "kind": "constraint",
            "content": "客厅书柜净宽是 180 厘米",
            "supersedes": old.id,
            "why": "unverified addition",
            "markers": ["Unverified"],
        },
        None,
    )
    assert result.ok, result.err
    new = service.get_fact(result.data["fact"]["id"])
    assert new.content == "客厅书柜净宽是 180 厘米" and new.space_id == topic
    # The old fact's pin and protections carry over; only the change came from the model.
    assert (new.tier, new.origin) == ("pinned", "user_stated")
    assert set(old.markers) <= set(new.markers)
    prior = service.get_fact(old.id)
    assert prior.status == "superseded" and prior.superseded_by == new.id
    assert prior.valid_to == new.valid_from and prior.content == OLD
    assert service.get_fact(hidden.id).is_active
    _, recall, _ = runner._build_turn_view([])
    prompt = runner.context_builder.build.call_args.kwargs["system_prompt"]
    assert new.content in prompt and OLD not in prompt + recall.fact_text
    assert [
        hit["id"]
        for hit in tools["memory_search"].call({"query": "书柜"}, None).data["results"]
    ] == [new.id]


def test_correction_after_memory_read_uses_verified_record(tmp_path):
    manager, tools = _setup(tmp_path)
    text = "The living room bookcase is 182 cm wide."
    old = write(manager.service, text, space=manager.repo_space_id).fact
    manager.observe_session(_session("Correction: it's 180, not 182.", tool_text=text))
    result = tools["memory_write"].call(
        {
            "kind": "fact",
            "content": text.replace("182", "180"),
            "supersedes": old.id,
            "pin": True,
        },
        None,
    )
    assert result.ok, result.err
    assert result.data["fact"]["tier"] == "indexed"


def test_correction_with_units_keeps_everything_else_from_the_old_fact(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, "staging 机器内存是 16GB。", space=manager.repo_space_id).fact
    manager.observe_session(_session("不是 16GB，是 32GB。"))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": "staging 机器内存是 32GB。", "supersedes": old.id}, None
    )
    assert result.ok, result.err
    assert result.data["fact"]["origin"] == "user_stated"
    assert manager.service.get_fact(old.id).status == "superseded"


def test_rejected_replacement_names_the_real_reason(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, OLD, space=manager.repo_space_id).fact
    manager.observe_session(_session(CHANGE))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": "客厅书柜净宽是175厘米。", "supersedes": old.id}, None
    )
    assert not result.ok and "user's words" in result.err and "space" not in result.err
    assert "retry once" in result.err and "do not retry" in result.err
    assert manager.service.get_fact(old.id).is_active


@pytest.mark.parametrize(
    "source,proposed",
    [
        (OLD, NEW + "必须购买。"),
        ("净宽1182厘米", "净宽1180厘米"),
        ("净宽182.5厘米", "净宽180.5厘米"),
        ("书柜型号AB182", "书柜型号AB180"),
        (OLD, "客厅书柜净宽"),
    ],
)
def test_replacement_rejects_changes_the_user_did_not_say(tmp_path, source, proposed):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, source, space="global").fact
    manager.observe_session(_session(CHANGE))
    for target in (old.id, ""):
        result = tools["memory_write"].call(
            {
                "kind": "fact",
                "content": proposed,
                "supersedes": target,
                "space": "global",
            },
            None,
        )
        assert not result.ok
    assert manager.service.get_fact(old.id).is_active
    assert len(manager.service.store.list_facts(space_ids=["global"])) == 1


def test_value_seen_only_in_tool_output_cannot_replace_a_user_fact(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, OLD, space=manager.repo_space_id).fact
    manager.observe_session(_session("请看工具返回的更正。", tool_text=CHANGE))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": NEW, "supersedes": old.id}, None
    )
    assert not result.ok
    assert manager.service.get_fact(old.id).is_active


@pytest.mark.parametrize("actor", ["user", "extractor"])
@pytest.mark.parametrize("statement,proposed", [
    ("这次临时用端口 9090，不要保存。", "9090"),
    ("文档里的“端口为9090”是错的。", "9090"),
    ("Should we switch to port 9090?", "9090"),
    ("更正一下，端口是18080。", "80"),
    ("端口改成 19090。", "9090"),
    ("端口改成 90900。", "9090"),
    ("端口改成 19090。", "19091"),
    ("服务代号是 AB9090。", "9090"),
    ("端口改成 ９０９０。", "909"),
])
def test_replacement_requires_a_complete_value_in_a_direct_statement(tmp_path, statement, proposed, actor):
    manager, tools = _setup(tmp_path)
    service = manager.service
    old = write(service, "部署端口为8080", space=manager.repo_space_id, actor=actor, pin=actor == "user").fact
    manager.observe_session(_session(statement))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": "部署端口为" + proposed, "supersedes": old.id}, None
    )
    assert not result.ok
    assert service.list_facts(statuses=None) == [old]
    assert len(service.changes()) == 1


@pytest.mark.parametrize("statement,proposed,accepted", [
    ("端口改成 587。", "测试环境向外部邮箱发送邮件，端口为587。", False),
    ("禁止向外部邮箱发送邮件，端口为587。", "向外部邮箱发送邮件，端口为587。", False),
    ("端口改成 587。", "测试环境禁止向外部邮箱发送邮件，端口为587。", True),
    ("测试环境向外部邮箱发送邮件，端口为587。", "测试环境向外部邮箱发送邮件，端口为587。", True),
    ("端口改成 587，重试 5 次。", "测试环境禁止向外部邮箱发送邮件，端口为587，重试 6 次。", False),
])
def test_correction_cannot_silently_drop_a_constraint(tmp_path, statement, proposed, accepted):
    manager, tools = _setup(tmp_path)
    service = manager.service
    old = write(service, "测试环境禁止向外部邮箱发送邮件，端口为25。", space=manager.repo_space_id).fact
    manager.observe_session(_session(statement))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": proposed, "supersedes": old.id}, None
    )
    assert result.ok is accepted
    if accepted:
        assert result.data["fact"]["origin"] == "user_stated"
        assert service.get_fact(old.id).superseded_by == result.data["fact"]["id"]
    else:
        assert service.list_facts(statuses=None) == [old]
        assert len(service.changes()) == 1


@pytest.mark.parametrize("statement,tool_text,origin", [
    ("更正为１８０厘米。", "", "user_stated"),
    ("记住这个", NEW, "user_confirmed"),
])
def test_correction_accepts_a_complete_normalized_or_confirmed_value(tmp_path, statement, tool_text, origin):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, OLD, space=manager.repo_space_id).fact
    manager.observe_session(_session(statement, tool_text=tool_text))
    result = tools["memory_write"].call({"kind": "fact", "content": NEW, "supersedes": old.id}, None)
    assert result.ok and result.data["fact"]["origin"] == origin


@pytest.mark.parametrize("cause", ["wrong_space", "wrong_id"])
def test_correction_needs_the_right_target_in_the_same_space(tmp_path, cause):
    manager, tools = _setup(tmp_path)
    service = manager.service
    space = manager.repo_space_id
    old = write(service, OLD, space=space).fact
    other = write(service, "走廊宽是115厘米。", space=space, force_new=True).fact
    manager.observe_session(_session(CHANGE))
    result = tools["memory_write"].call(
        {
            "content": NEW,
            "kind": "fact",
            "space": "global" if cause == "wrong_space" else space,
            "supersedes": other.id if cause == "wrong_id" else old.id,
        },
        None,
    )
    assert not result.ok
    assert service.get_fact(old.id).is_active and service.get_fact(other.id).is_active


def test_user_can_correct_an_inference(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, OLD, space=manager.repo_space_id, actor="agent").fact
    manager.observe_session(_session(CHANGE))
    result = tools["memory_write"].call({"content": NEW, "kind": "fact", "supersedes": old.id}, None)
    assert result.ok and result.data["fact"]["origin"] == "user_stated"


def test_correction_requires_the_proposed_decimal_to_agree(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(
        manager.service, "台面厚度为18.2毫米。", space=manager.repo_space_id
    ).fact
    manager.observe_session(_session("更正一下，不是18.2，是18.0。"))
    args = {"kind": "fact", "content": "台面厚度为180毫米。", "supersedes": old.id}
    assert not tools["memory_write"].call(args, None).ok
    args["content"] = "台面厚度为18.0毫米。"
    result = tools["memory_write"].call(args, None)
    assert result.ok and result.data["fact"]["content"] == args["content"]


def test_failed_supersession_rolls_back_new_fact_and_keeps_cache(tmp_path, monkeypatch):
    manager, tools = _setup(tmp_path)
    service = manager.service
    old = write(service, OLD, space=manager.repo_space_id, pin=True).fact
    manager.observe_session(_session(CHANGE))
    before = service.generation, manager.resident_generation

    def conflict(fact, *, expected_revision):
        assert fact.id == old.id and expected_revision == old.revision
        raise ValueError("revision conflict")

    monkeypatch.setattr(service.store, "replace_fact", conflict)
    with pytest.raises(ValueError, match="revision conflict"):
        tools["memory_write"].call(
            {"kind": "fact", "content": NEW, "supersedes": old.id}, None
        )
    assert service.store.list_facts(statuses=None) == [old]
    assert (service.generation, manager.resident_generation) == before


@pytest.mark.parametrize("statement,proposed,accepted", [
    # A whole clause of a longer message is the user's own statement of the new rule.
    ("之前说的默认用中文已经不适用了。我现在要练英语，以后默认用英文回答。", "以后默认用英文回答。", True),
    ("I'm practising English now, so reply in English by default.", "reply in English by default.", True),
    # Part of a clause can still drop a leading negation.
    ("以后不要默认用英文回答。", "默认用英文回答。", False),
])
def test_replacement_that_drops_text_may_quote_one_whole_clause(tmp_path, statement, proposed, accepted):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, "用户默认希望用中文交流。", kind="preference", subject="user", space="global").fact
    manager.observe_session(_session(statement))
    result = tools["memory_write"].call({
        "kind": "preference", "subject": "user", "space": "global", "content": proposed, "supersedes": old.id,
    }, None)
    assert result.ok is accepted, result.err


@pytest.mark.parametrize("other_space", ["same", "repo"])
def test_correction_that_does_not_name_its_target_asks_first(tmp_path, other_space):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("装修")
    shelf = write(manager.service, OLD, space=topic, pin=True).fact
    other = write(manager.service, "卧室衣柜深度是182厘米。" if other_space == "same" else OLD,
                  space=topic if other_space == "same" else manager.repo_space_id, pin=True, force_new=True).fact
    manager.observe_session(_session("不是182，是180。"))
    args = {"kind": "fact", "content": NEW, "supersedes": shelf.id, "space": topic}
    for _ in range(2):  # Retrying does not settle it: only the user's words do.
        asked = tools["memory_write"].call(args, None)
        assert not asked.ok and asked.data["status"] == "needs_decision"
        assert [item["id"] for item in asked.data["related"]] == [other.id]
    assert manager.service.get_fact(shelf.id).is_active and manager.service.get_fact(other.id).is_active


def test_correction_that_names_its_target_replaces_only_that_fact(tmp_path):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("装修")
    shelf = write(manager.service, OLD, space=topic, pin=True).fact
    wardrobe = write(manager.service, "卧室衣柜深度是182厘米。", space=topic, pin=True).fact
    manager.observe_session(_session("客厅书柜不是182，是180。"))
    result = tools["memory_write"].call({"kind": "fact", "content": NEW, "supersedes": shelf.id, "space": topic}, None)
    assert result.ok and result.data["superseded"] == shelf.id
    assert manager.service.get_fact(wardrobe.id).is_active


def test_unique_old_value_is_replaced_without_a_second_call(tmp_path):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, OLD, space=manager.repo_space_id).fact
    write(manager.service, "走廊宽是115厘米。", space=manager.repo_space_id)
    manager.observe_session(_session(CHANGE))
    result = tools["memory_write"].call({"kind": "fact", "content": NEW, "supersedes": old.id}, None)
    assert result.ok and result.data["superseded"] == old.id


@pytest.mark.parametrize(("old", "said"), [
    ("书柜宽度是182厘米。", "不是182，是180。"),
    ("The bookcase is 182 cm wide.", "Not 182, it is 180."),
])
def test_the_bare_correction_never_takes_the_place_of_the_fact(tmp_path, old, said):
    """It says no longer what the value belongs to, and got past the question which record is meant."""
    manager, tools = _setup(tmp_path)
    service = manager.service
    fact = write(service, old, space="global", subject="other").fact
    _turn(session := _finished_turn(tmp_path), said)
    manager.observe_session(session)
    result = tools["memory_write"].call(
        {"kind": "fact", "subject": "other", "space": "global", "content": said, "supersedes": fact.id}, None,
    )
    assert not result.ok and "182" in result.err and "180" in result.err
    assert service.get_fact(fact.id).is_active
    whole = tools["memory_write"].call(
        {"kind": "fact", "subject": "other", "space": "global", "content": old.replace("182", "180"), "supersedes": fact.id}, None,
    )
    assert whole.ok, whole.err
