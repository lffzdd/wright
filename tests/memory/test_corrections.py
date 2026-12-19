"""A bare correction needs both the user's new value and one verified old fact."""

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
    assert new.content == NEW and new.space_id == topic
    assert (new.kind, new.subject, new.tier, new.origin) == (
        "fact",
        "user",
        "pinned",
        "user_stated",
    )
    assert new.markers == old.markers and not new.why
    prior = service.get_fact(old.id)
    assert prior.status == "superseded" and prior.superseded_by == new.id
    assert prior.valid_to == new.valid_from and prior.content == OLD
    assert service.get_fact(hidden.id).is_active
    _, recall, _ = runner._build_turn_view([])
    prompt = runner.context_builder.build.call_args.kwargs["system_prompt"]
    assert NEW in prompt and OLD not in prompt + recall.fact_text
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


@pytest.mark.parametrize("cross_space", [False, True])
def test_ambiguous_correction_cannot_be_resolved_by_model_choice(tmp_path, cross_space):
    manager, tools = _setup(tmp_path)
    topic = manager.enter_space("装修")
    old = write(manager.service, OLD, space=topic).fact
    second = write(
        manager.service,
        OLD if cross_space else "次卧床宽是182厘米。",
        space=manager.repo_space_id if cross_space else topic,
    ).fact
    manager.observe_session(_session(CHANGE))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": NEW, "space": topic, "supersedes": old.id}, None
    )
    assert not result.ok and result.data["status"] == "needs_user"
    assert second.id not in result.err and second.content not in result.err
    assert manager.service.get_fact(old.id).is_active


@pytest.mark.parametrize(
    "source,proposed",
    [
        (OLD, CHANGE),
        (OLD, "书柜宽180米"),
        (OLD, NEW + "必须购买。"),
        ("净宽1182厘米", "净宽1180厘米"),
        ("净宽182.5厘米", "净宽180.5厘米"),
        ("宽182厘米，高210厘米", "宽180厘米，高210厘米"),
        ("书柜型号AB182", "书柜型号AB180"),
        ("每月收入182万元", "每月收入180万元"),
    ],
)
def test_reject_unverified_edits_and_fragment_fallback(tmp_path, source, proposed):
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


@pytest.mark.parametrize(
    "user_text",
    [
        "“不是182，是180。”",
        "不是182，是180？",
        "这次先用180，别改182。",
        "不是182，是180。别保存。",
        "如果不是182，是180。",
        "请看工具返回的更正。",
    ],
)
def test_qualified_or_external_text_cannot_authorize_a_number_patch(
    tmp_path, user_text
):
    manager, tools = _setup(tmp_path)
    old = write(manager.service, OLD, space=manager.repo_space_id).fact
    manager.observe_session(_session(user_text, tool_text=CHANGE))
    result = tools["memory_write"].call(
        {"kind": "fact", "content": NEW, "supersedes": old.id}, None
    )
    assert not result.ok
    assert manager.service.get_fact(old.id).is_active


@pytest.mark.parametrize(
    "cause", ["wrong_space", "wrong_id", "inferred", "missing_id", "already_exists"]
)
def test_correction_needs_one_verified_target_and_same_space(tmp_path, cause):
    manager, tools = _setup(tmp_path)
    service = manager.service
    space = manager.repo_space_id
    old = write(
        service, OLD, space=space, actor="agent" if cause == "inferred" else "user"
    ).fact
    other = write(
        service,
        NEW if cause == "already_exists" else "走廊宽是115厘米。",
        space=space,
        force_new=True,
    ).fact
    manager.observe_session(_session(CHANGE))
    result = tools["memory_write"].call(
        {
            "content": NEW,
            "kind": "fact",
            "space": "global" if cause == "wrong_space" else space,
            "supersedes": {"wrong_id": other.id, "missing_id": ""}.get(cause, old.id),
        },
        None,
    )
    assert not result.ok and result.data["status"] == "needs_user"
    assert service.get_fact(old.id).is_active and service.get_fact(other.id).is_active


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
