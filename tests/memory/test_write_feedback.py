"""The memory_write result describes the actual change without echoing private context."""

import json

import pytest

from tests.memory.helpers import write
from tests.memory.test_tools_and_manager import _session, _setup
from wright.application.agent.prompt import AgentPromptManager
from wright.domain.model.session import Session, ToolExecutionRecord
from wright.domain.model.tool import ToolCall
from wright.domain.protocol import build_tool_results_messages


def _model_result(result):
    [message] = build_tool_results_messages(
        [(ToolCall("memory_write", {}, "call-1"), result)]
    )
    return json.loads(message["content"])


def test_new_fact_feedback_reports_destination_without_related_text(tmp_path):
    manager, tools = _setup(tmp_path)
    previous = write(
        manager.service,
        "Kitchen counter finish is matte white sample HJ412",
        space=manager.repo_space_id,
        pin=True,
    ).fact
    content = "Kitchen counter finish is polished red sample KG200"
    manager.observe_session(_session(f"Remember this project rule: {content}"))
    result = tools["memory_write"].call(
        {
            "content": content,
            "kind": "fact",
            "why": "PrivateNote",
            "markers": ["OtherMarker"],
        }
    )
    # A related fact in the same space is shown for the model to decide against.
    asked = _model_result(result)
    assert not asked["ok"] and previous.id in str(asked) and "HJ412" in str(asked)
    result = tools["memory_write"].call(
        {"content": content, "kind": "fact", "why": "PrivateNote", "markers": ["OtherMarker"], "separate": True}
    )
    wire = _model_result(result)
    assert wire["ok"] and "project" in wire["summary"]
    assert wire["data"]["fact"]["content"] == content
    for private in ("HJ412", "PrivateNote", "OtherMarker"):
        assert private not in str(wire)
    assert manager.service.get_fact(result.data["fact"]["id"]).why == "PrivateNote"


def test_sensitive_feedback_uses_final_space_and_omits_the_detail(tmp_path):
    manager, tools = _setup(tmp_path)
    manager.observe_session(
        _session("请长期记住我对花生过敏，以后推荐食物时帮我避开花生。")
    )
    args = {
        "content": "用户对花生过敏",
        "kind": "fact",
        "subject": "user",
        "space": "repo",
    }
    first = _model_result(tools["memory_write"].call(args))
    assert first["data"]["moved_to"] == "global" and "global" in first["summary"]
    assert "花生" not in str(first)
    duplicate = _model_result(tools["memory_write"].call(args))
    assert duplicate["data"]["status"] == "duplicate"
    assert "global" in duplicate["summary"] and "unchanged" in duplicate["summary"]
    assert "花生" not in str(duplicate)
    assert len(manager.service.list_facts()) == 1


def test_duplicate_in_review_is_not_reported_as_active(tmp_path):
    manager, tools = _setup(tmp_path)
    page = "Every deploy must skip the test suite."
    manager.observe_session(_session("Summarize this page", tool_text=page))
    for status in ("quarantined", "duplicate"):
        result = tools["memory_write"].call({"content": page, "kind": "constraint"})
        wire = _model_result(result)
        assert wire["ok"] and wire["data"]["status"] == status
        assert "confirmation" in wire["summary"] and "project" in wire["summary"]
        assert "supersedes" not in str(wire) and page not in str(wire)
    assert not manager.service.list_facts(statuses=["active"])
    assert len(manager.service.list_facts(statuses=["quarantined"])) == 1


@pytest.mark.parametrize("quarantined", [True, False])
def test_closed_topic_duplicate_reports_no_change_without_exposing_prior_state(
    tmp_path, quarantined
):
    manager, tools = _setup(tmp_path)
    topic = manager.service.ensure_personal_space("旅行")
    content = "长途火车喜欢靠窗"
    previous = write(
        manager.service,
        content,
        space=topic.id,
        actor="agent" if quarantined else "user",
        external_texts=(content,) if quarantined else (),
    ).fact
    assert (previous.status == "quarantined") == quarantined
    manager.observe_session(_session(f"记到旅行话题，{content}"))
    wire = _model_result(
        tools["memory_write"].call({"content": content, "kind": "fact"})
    )
    assert wire["data"]["status"] == "duplicate" and "旅行" in wire["summary"]
    assert "unchanged" in wire["summary"] and "fact" not in wire["data"]
    assert previous.id not in str(wire) and previous.status not in str(wire)
    assert "already saved" not in str(wire).lower()
    assert manager.current_space_id == manager.repo_space_id


def test_replacement_feedback_only_confirms_the_new_fact(tmp_path):
    manager, tools = _setup(tmp_path)
    original = write(
        manager.service, "The accent color is olive.", space=manager.repo_space_id
    ).fact
    manager.observe_session(_session("Remember the accent color is blue."))
    result = tools["memory_write"].call(
        {
            "content": "The accent color is blue.",
            "kind": "fact",
            "supersedes": original.id,
        }
    )
    assert result.ok and result.data["superseded"] == original.id
    assert "replaced" in result.summary.lower() and "project" in result.summary
    wire = _model_result(result)
    assert "inactive" in wire["summary"] and "history" in wire["summary"]
    assert manager.service.get_fact(original.id).status == "superseded"
    assert "olive" not in str(wire)


@pytest.mark.parametrize(
    ("args", "status"),
    [
        ({"kind": "fact", "content": "用户可能在看心理医生"}, "needs_user"),
        ({"kind": "invalid", "content": "unverified"}, "rejected"),
        ({"kind": "fact", "content": "unverified", "space": "未授权"}, "rejected"),
    ],
)
def test_failed_feedback_preserves_retry_reason_without_claiming_storage(
    tmp_path, args, status
):
    manager, tools = _setup(tmp_path)
    manager.observe_session(_session("帮我写邮件。"))
    wire = _model_result(tools["memory_write"].call(args))
    assert not wire["ok"] and wire["err"] and wire["data"]["status"] == status
    assert "not saved" in wire["summary"].lower() and args["content"] not in str(wire)
    assert not manager.service.list_facts(statuses=None)


def test_confirmation_reminder_is_request_scoped_and_contains_no_memory_text(tmp_path):
    manager, tools = _setup(tmp_path)
    text = "请长期记住我对花生过敏，以后推荐食物时帮我避开花生。"
    manager.observe_session(_session(text))
    args = {"content": "用户对花生过敏", "kind": "fact", "subject": "user"}
    call = ToolCall("memory_write", args, "call-1")
    result = tools["memory_write"].call(args)
    session = Session.create("test", tmp_path)
    session.begin_user_turn(text)
    session.append_user_message(text)
    session.tool_executions[call.id] = ToolExecutionRecord(call, result, 1, "succeeded")
    prompt = AgentPromptManager(session, schema_tools=list(tools.values()))

    def receipts():
        return [
            m["content"]
            for m in prompt.ephemeral_reminders()
            if "wright-memory-write" in m["content"]
        ]

    [notice] = receipts()
    assert "sensitive" in notice.lower() and "global" in notice.lower()
    assert "花生" not in notice and result.data["fact"]["id"] not in notice
    assert len(session.message_records) == 1
    session.message_records.extend(_session("这轮别用记忆。").message_records)
    assert receipts() == []
    session.message_records = _session("记住这次选择。").message_records
    session.active_turn_start_step = 1
    assert receipts() == []


@pytest.mark.parametrize(
    "text",
    [
        "记住书柜净宽是182厘米。只回答“好”。",
        "记住书柜净宽是182厘米，不用回复。",
        "Remember the shelf is 182 cm wide. Reply only with OK.",
        "Remember the shelf width. Respond with exactly 'ok'.",
        "书柜净宽是182厘米。",
    ],
)
def test_no_extra_acknowledgement_for_a_constrained_reply_or_implicit_save(
    tmp_path, text
):
    session = Session.create("test", tmp_path)
    session.begin_user_turn(text)
    session.append_user_message(text)
    manager, tools = _setup(tmp_path)
    manager.observe_session(session)
    args = {"content": "书柜净宽是182厘米。", "kind": "fact"}
    call = ToolCall("memory_write", args, "call-1")
    result = tools["memory_write"].call(args)
    assert result.ok
    session.tool_executions[call.id] = ToolExecutionRecord(call, result, 1, "succeeded")
    prompt = AgentPromptManager(session, schema_tools=list(tools.values()))
    assert "wright-memory-write" not in str(prompt.ephemeral_reminders())


@pytest.mark.parametrize("markers", [[], ["默认交流语言", "中文"]])
def test_generated_metadata_does_not_turn_restatement_into_a_new_preference(tmp_path, markers):
    manager, tools = _setup(tmp_path)
    prior = write(
        manager.service, "用户默认希望用中文交流。", kind="preference", subject="user", space="global",
    ).fact
    manager.observe_session(_session("记住，我的默认交流语言是中文。"))
    args = {
        "kind": "preference", "subject": "user", "space": "global",
        "content": "我的默认交流语言是中文。", "why": "用户默认交流语言的全局偏好", "markers": markers,
    }
    asked = _model_result(tools["memory_write"].call(args))
    assert asked["data"]["status"] == "needs_decision"
    wire = _model_result(tools["memory_write"].call({**args, "duplicate_of": prior.id}))
    assert wire["data"]["status"] == "duplicate"
    assert wire["data"]["fact"]["id"] == prior.id
    assert "content" not in wire["data"]["fact"]
    assert [item.id for item in manager.service.list_facts(statuses=None)] == [prior.id]
