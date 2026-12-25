import json
import os

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.llm import UsageRecord
from wright.domain.model.session import Session
from wright.domain.model.session.errors import CheckpointError
from wright.domain.model.session.session import DEFAULT_MAX_STEPS
from wright.domain.model.tool import ArtifactRef, ToolCall, ToolResult
from wright.domain.policy.permission.settings import PermissionRule
from wright.domain.protocol import build_tool_results_messages
from wright.infrastructure.persistence.session.repository import FileSessionRepository


def _restore_authorization(session):
    from wright.application.permission.service import PermissionService
    from wright.infrastructure.config.permission_store import FilePermissionRepository
    from wright.infrastructure.runtime import LocalExecutionBackend

    service = PermissionService(FilePermissionRepository(session.project_root))
    service.restore(session, LocalExecutionBackend(session.workspace_dir, session.get_cwd))


def _populated_session(tmp_path):
    workspace = tmp_path / "workspace"
    cwd = workspace / "nested"
    cwd.mkdir(parents=True)
    session = Session.create("checkpoint goal", workspace, max_steps=9)
    session.begin_user_turn("checkpoint goal")
    session.append_message({"role": "system", "content": "system"})
    session.append_message({"role": "user", "content": "do it"})
    session.set_cwd(cwd)
    extra = tmp_path / "extra-root"
    extra.mkdir()
    session.authorization.add_rule(PermissionRule.from_mapping({"id": "checkpoint-directory", "lifetime": "session", "kind": "directory", "tool_name": "*",
                                 "root": str(extra), "pattern": "", "operations": ["file_read", "file_write"], "recursive": True}))

    session.plan_manager.apply_steps([
        {"title": "write", "status": "completed", "note": "written"},
        {"title": "test", "status": "completed", "note": "passed"},
    ], objective="ship")

    call = ToolCall("write", {"file": "a.txt", "content": "ok"}, "call_1")
    tool_turn = session.record_assistant_turn(
        assistant_raw="",
        parsed={"tool_calls": [{"name": call.name, "arguments": call.arguments}]},
        route="tool_calls",
        tool_calls=[call],
    )
    session.record_usage_for_turn(tool_turn, UsageRecord(10, 4, 14))
    result = ToolResult.success({"path": str(workspace / "a.txt")})
    result = ToolResult.success(
        {"path": str(workspace / "a.txt")}, summary="saved file", display={"shown": "to the UI"},
        artifacts=(ArtifactRef("artifact_a", "text/plain", "a.txt", 2, "", "call_1", "artifact_a"),),
    )
    session.record_tool_execution("call_1", result, started_at=1.5, ended_at=2.0)
    session.append_message(build_tool_results_messages([(call, result)])[0])

    final_turn = session.record_assistant_turn(
        assistant_raw="done",
        parsed={"tool_calls": [], "final_answer": "done"},
        route="final",
    )
    session.record_verification(final_turn, True, [])
    session.mark_completed()
    return session


def test_checkpoint_round_trips_complete_session_state(tmp_path):
    original = _populated_session(tmp_path)
    original.model_name = "selected-model"
    original.reasoning_effort = "high"
    assert original.active_run() is not None
    original.active_run().model_config = {
        "model": "run-selected-model", "transport": "responses"
    }
    store = FileSessionRepository(tmp_path / "checkpoints")

    path = store.save(original)
    restored = store.load(original.session_id)

    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
    assert restored.session_id == original.session_id
    assert restored.current_run_status() == "completed"
    assert restored.current_goal() == "checkpoint goal"
    assert restored.get_cwd() == original.get_cwd()
    assert restored.wire_messages() == original.wire_messages()
    assert [record.source for record in restored.message_records] == [
        record.source for record in original.message_records
    ]
    assert restored.step_count == original.step_count
    assert restored.active_turn_start_step == original.active_turn_start_step
    assert (
        restored.active_turn_start_message_index
        == original.active_turn_start_message_index
    )
    assert restored.total_usage == original.total_usage
    assert restored.model_name == "selected-model"
    assert restored.reasoning_effort == "high"
    assert restored.current_run() is not None
    assert restored.current_run().model_config == {
        "model": "run-selected-model", "transport": "responses"
    }
    assert restored.project_root == original.workspace_dir
    assert restored.authorization.rules == original.authorization.rules
    assert restored.environment == "local"
    assert restored.committed_turn_ids == [original.agent_root_turn_id]
    assert restored.plan_manager.snapshot() == original.plan_manager.snapshot()
    assert restored.plan_manager.apply_steps is not None

    execution = restored.tool_executions["call_1"]
    assert execution.call.arguments["file"] == "a.txt"
    assert execution.result.ok is True
    assert execution.result.summary == "saved file"
    assert execution.result.display == {"shown": "to the UI"}
    assert execution.result.artifacts[0].id == "artifact_a"
    assert execution.started_at == 1.5
    assert execution.ended_at == 2.0
    assert restored.turns[-1].verification.approved is True
    assert restored.assistant_raw(restored.turns[-1]) == "done"
    assert not list(store.directory.glob("*.tmp"))


def test_committed_turn_marker_prevents_stale_running_checkpoint_replay(tmp_path):
    original = _populated_session(tmp_path)
    store = FileSessionRepository(tmp_path / "checkpoints")
    path = store.save(original)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["session"]["runs"][payload["session"]["active_run_id"]]["status"] = "running"
    path.write_text(json.dumps(payload), encoding="utf-8")
    restored = store.load(original.session_id)

    class NoReplayLLM:
        context_limit = 128_000

        def __call__(self, messages, *, tools):
            raise AssertionError("committed turn must not be replayed")

    agent = create_agent(NoReplayLLM(), [], restored, checkpoint_store=store)

    assert agent.continue_run() == "done"
    assert restored.current_run_status() == "completed"


def test_reopened_turn_revokes_its_commit_marker(tmp_path):
    session = _populated_session(tmp_path)
    assert session.is_turn_committed()

    session.revoke_turn_commit()

    assert not session.is_turn_committed()


@pytest.mark.parametrize("version", range(1, 8))
def test_old_checkpoint_versions_are_rejected_without_rewriting(tmp_path, version):
    original = _populated_session(tmp_path)
    store = FileSessionRepository(tmp_path / "checkpoints")
    path = store.save(original)
    payload = json.loads(path.read_text())
    payload["version"] = version
    path.write_text(json.dumps(payload))
    before = path.read_bytes()
    with pytest.raises(CheckpointError, match="only version 8"):
        store.load(original.session_id)
    assert path.read_bytes() == before


def test_restored_plan_continues_step_ids_without_collision(tmp_path):
    original = _populated_session(tmp_path)
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.save(original)
    restored = store.load(original.session_id)

    restored.plan_manager.apply_steps([{"title": "new", "status": "pending"}], objective="next")
    assert restored.plan_manager.snapshot()["steps"][0]["id"] == "step_1"


def test_checkpoint_does_not_restore_live_autonomy_handles(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session = Session.create("autonomous", workspace)
    store = FileSessionRepository(tmp_path / "checkpoints")

    store.save(session)
    store.load(session.session_id)
    text = store.path_for(session.session_id).read_text(encoding="utf-8")

    assert "durable_task_store" not in text
    assert "autonomy_scheduler" not in text
    assert "job_scheduler" not in text
    assert "loop_registry" not in text
    assert "agent_background" not in text
    assert "durable_store" not in text
    assert "process_registry" not in text
    assert "RuntimeResources" not in text


def test_unknown_checkpoint_version_is_rejected(tmp_path):
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.directory.mkdir()
    path = store.path_for("abc123")
    path.write_text(json.dumps({"version": 999, "session": {}}))

    with pytest.raises(CheckpointError, match="version"):
        store.load("abc123")


def test_checkpoint_requires_message_provenance(tmp_path):
    from wright.infrastructure.persistence.session.codec import (
        _deserialize_session,
        _serialize_session,
    )

    payload = _serialize_session(_populated_session(tmp_path))
    del payload["session"]["message_records"][0]["source"]
    with pytest.raises(CheckpointError, match="source"):
        _deserialize_session(payload)


def test_checkpoint_refuses_missing_workspace(tmp_path):
    session = Session.create("goal", tmp_path / "missing")
    store = FileSessionRepository(tmp_path / "checkpoints")

    with pytest.raises(CheckpointError, match="workspace_dir does not exist"):
        store.save(session)


def test_latest_checkpoint_uses_most_recent_file(tmp_path):
    store = FileSessionRepository(tmp_path / "checkpoints")
    first = _populated_session(tmp_path / "first")
    second = _populated_session(tmp_path / "second")
    store.save(second)
    store.save(first)
    # Set, not left to the clock: Windows gives two files saved within some 15 ms the same time.
    os.utime(store.path_for(first.session_id), (1_000, 1_000))
    os.utime(store.path_for(second.session_id), (1_001, 1_001))

    assert store.load_latest().session_id == second.session_id


class SimulatedProcessDeath(BaseException):
    """Stands in for the process dying mid-request (not a handled error)."""


class CrashLLM:
    context_limit = 128_000

    def __call__(self, messages, **kwargs):
        raise SimulatedProcessDeath("simulated process crash")
        yield


class FinalLLM:
    context_limit = 128_000

    def __init__(self):
        self.messages = None

    def __call__(self, messages, **kwargs):
        self.messages = list(messages)
        yield event(response(content="resumed", calls=[]))


def test_agent_continues_running_checkpoint_without_new_user_message(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = FileSessionRepository(tmp_path / "checkpoints")
    first_session = Session.create("placeholder", workspace)
    first_agent = create_agent(
        CrashLLM(), [], first_session, checkpoint_store=store
    )

    with pytest.raises(SimulatedProcessDeath, match="simulated process crash"):
        first_agent.run("survive this", max_steps=3)

    restored = store.load(first_session.session_id)
    assert restored.current_run_status() == "running"
    user_messages_before = [
        message for message in restored.messages if message.get("role") == "user"
    ]

    llm = FinalLLM()
    second_agent = create_agent(
        llm, [], restored, checkpoint_store=store
    )
    assert second_agent.continue_run() == "resumed"
    assert restored.current_run_status() == "completed"
    assert [
        message for message in restored.messages if message.get("role") == "user"
    ] == user_messages_before
    assert len([m for m in restored.messages if m.get("role") == "system"]) == 1


def test_pending_tool_calls_recover_as_unknown_instead_of_replaying(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session = Session.create("goal", workspace)
    session.begin_user_turn("write once")
    session.append_message({"role": "user", "content": "write once"})
    call = ToolCall("write", {"file": "a.txt", "content": "x"}, "c1")
    session.record_assistant_turn(
        "pending tool call",
        {"tool_calls": []},
        "tool_calls",
        [call],
    )
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.save(session)

    restored = store.load(session.session_id)

    execution = restored.tool_executions["c1"]
    assert execution.status == "failed"
    assert execution.result.data["error"]["type"] == "tool_execution_interrupted"
    assert "outcome is unknown" in execution.result.err
    assert "tool_execution_interrupted" in restored.messages[-1]["content"]


def test_list_recent_sessions(tmp_path):
    store = FileSessionRepository(tmp_path / "checkpoints")
    s1 = _populated_session(tmp_path)
    store.save(s1)

    recent = store.list_recent_sessions(limit=5)
    assert len(recent) == 1
    assert recent[0]["session_id"] == s1.session_id
    assert recent[0]["user_goal"] == "checkpoint goal"
    assert recent[0]["status"] == "completed"


def test_legacy_json_checkpoint_requires_the_preserved_version(tmp_path):
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.directory.mkdir()
    store.path_for("legacy").write_text(json.dumps({"version": 1, "session": {}}))
    with pytest.raises(CheckpointError, match="only version 8"):
        store.load("legacy")


def test_recovery_inserts_all_missing_results_before_later_messages(tmp_path):
    session = Session.create("goal", tmp_path)
    calls = [ToolCall("write", {}, "c1"), ToolCall("read", {}, "c2")]
    session.record_assistant_turn("checking", {}, "tool_calls", calls)
    # A successful call whose result had not reached the transcript before crash.
    session.record_tool_execution("c1", ToolResult.success("already finished"))
    session.append_message({"role": "user", "content": "later reminder"})
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.save(session)
    restored = store.load(session.session_id)
    wire = restored.wire_messages()
    assert [message["role"] for message in wire] == ["assistant", "tool", "tool", "user"]
    assert [message["tool_call_id"] for message in wire[1:3]] == ["c1", "c2"]
    assert json.loads(wire[1]["content"])["data"] == "already finished"
    assert json.loads(wire[2]["content"])["ok"] is False
    store.save(restored)
    assert store.load(session.session_id).wire_messages() == wire


def test_checkpoint_snaps_cwd_back_when_outside_granted_roots(tmp_path):
    workspace = tmp_path / "workspace"
    extra = tmp_path / "extra"
    workspace.mkdir()
    extra.mkdir()
    session = Session.create("outside cwd", workspace)
    session.authorization.add_rule(PermissionRule.from_mapping({"id": "checkpoint-directory", "lifetime": "session", "kind": "directory", "tool_name": "*",
                                 "root": str(extra), "pattern": "", "operations": ["file_read", "file_write"], "recursive": True}))
    session.set_cwd(tmp_path)
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.save(session)

    restored = store.load(session.session_id)
    _restore_authorization(restored)
    assert restored.get_cwd() == workspace
    assert restored.authorization.rules[0].root == str(extra.resolve())

    session.set_cwd(extra)
    store.save(session)
    kept = store.load(session.session_id)
    _restore_authorization(kept)
    assert kept.get_cwd() == extra.resolve()


def test_checkpoint_with_legacy_active_deferred_tools_still_loads(tmp_path):
    original = _populated_session(tmp_path)
    store = FileSessionRepository(tmp_path / "checkpoints")
    path = store.save(original)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["session"]["active_deferred_tools"] = ["web_search", "schedule_task"]
    path.write_text(json.dumps(data), encoding="utf-8")

    restored = store.load(original.session_id)

    assert restored.session_id == original.session_id
    assert not hasattr(restored, "active_deferred_tools")


@pytest.mark.parametrize("saved, restored", [(50, DEFAULT_MAX_STEPS), (9, 9)])
def test_only_the_old_default_step_limit_is_raised_on_restore(tmp_path, saved, restored):
    session = Session.create("goal", tmp_path, max_steps=saved)
    repository = FileSessionRepository(tmp_path / "sessions")
    repository.save(session)
    assert repository.load(session.session_id).max_steps == restored
