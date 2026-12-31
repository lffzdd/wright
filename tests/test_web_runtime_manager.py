import argparse
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.model_helpers import use_local_provider
from wright.application.lifecycle import LifecycleManager
from wright.application.session_runtime.live_resources import RuntimeResources
from wright.application.session_runtime.publisher import EventPublisher
from wright.application.workspace import timeline as timeline_module
from wright.domain.model.llm import UsageRecord
from wright.domain.model.scheduling import TriggerSpec
from wright.domain.model.session import Session, SessionAuthorization
from wright.domain.model.tool import ArtifactRef, ToolCall, ToolResult
from wright.domain.model.workspace.project import ProjectContext
from wright.interfaces import session_handle as handle_module
from wright.interfaces.interaction import InteractionBroker
from wright.interfaces.web import runtime_manager as runtime_module
from wright.interfaces.web.runtime_manager import (
    RuntimeManager,
    RuntimeManagerError,
    SessionHandle,
)


def _fake_runtime(session_id, root):
    publisher = EventPublisher(project_id="project", session_id=session_id)
    return SimpleNamespace(
        session_state=SimpleNamespace(
            agent_task_id=None,
            session_id=session_id,
            authorization=SessionAuthorization(session_id),
            status="running",
            user_goal="test",
            work=None,
            model_name="model",
            environment="worktree",
            execution_mode="sandbox",
            workspace_dir=root,
            project_root=root,
            base_commit="abc", base_branch=None,
            branch_name=f"wright/{session_id}",
            context_tokens=0,
            task_usage=UsageRecord,
            turns=[],
            plan_manager=SimpleNamespace(snapshot=lambda: {"steps": []}),
        ),
        publisher=publisher,
        interaction_broker=InteractionBroker(publisher),
        event_queue=queue.Queue(),
        agent_idle=threading.Event(),
        cancellation_event=threading.Event(),
        llm=SimpleNamespace(context_limit=128_000),
        runtime_resources=RuntimeResources(session_id),
        project_context=ProjectContext(
            project_root=root,
            execution_root=root,
            environment="worktree",
            base_commit="abc", base_branch=None,
            branch_name=f"wright/{session_id}",
        ),
    )


def test_a_snapshot_during_a_permission_change_does_not_deadlock(monkeypatch, tmp_path):
    """Both need the session lock and the publisher lock, so the order must agree."""
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    runtime = _fake_runtime("lock-order", tmp_path)
    session = Session.create("goal", tmp_path, session_id="lock-order")
    runtime.session_state = session
    runtime.agent_idle.set()
    changing, snapshotting = threading.Event(), threading.Event()

    def set_modes(state, **_modes):
        # The snapshot starts while this thread holds the session lock.
        changing.set()
        assert snapshotting.wait(timeout=5)
        time.sleep(0.3)
        runtime.publisher.publish("session.policy_updated", {"session_id": state.session_id})

    runtime.permissions = SimpleNamespace(set_modes=set_modes, policy_updated=None)
    handle = SessionHandle(runtime)

    def snapshot():
        assert changing.wait(timeout=5)
        snapshotting.set()
        handle.snapshot()

    workers = [
        threading.Thread(target=handle.service.set_execution_policy, kwargs={"permission_mode": "acceptEdits"}, daemon=True),
        threading.Thread(target=snapshot, daemon=True),
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=5)
    assert not [worker for worker in workers if worker.is_alive()]
    handle.service.close(wait_timeout=5)


def test_a_snapshot_without_the_transcript_does_not_build_it(monkeypatch, tmp_path):
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    runtime = _fake_runtime("panels", tmp_path)
    runtime.session_state = Session.create("goal", tmp_path, session_id="panels")
    handle = SessionHandle(runtime)
    whole = handle.snapshot()

    def unexpected(*_args, **_kwargs):
        raise AssertionError("the conversation was projected")

    monkeypatch.setattr(handle_module, "project_history", unexpected)
    monkeypatch.setattr(timeline_module, "project_timeline", unexpected)
    panels = handle.snapshot(transcript=False)
    assert whole.keys() - panels.keys() == {"history", "timeline", "active_turn"}
    assert panels["last_seq"] == whole["last_seq"]


def test_snapshot_uses_live_response_projection_after_event_ring_eviction(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    runtime = _fake_runtime("live-snapshot", tmp_path)
    session = Session.create("active goal", tmp_path, session_id="live-snapshot")
    session.begin_user_turn("active goal")
    runtime.session_state = session
    runtime.publisher = EventPublisher(
        project_id="project", session_id=session.session_id, max_events=1
    )
    runtime.interaction_broker = InteractionBroker(runtime.publisher)
    resources = RuntimeResources(session.session_id)
    runtime.runtime_resources = resources
    run = session.active_run()
    assert run is not None
    runtime.publisher.publish(
        "turn.started", {"prompt": "active goal", "run_id": run.run_id, "message_index": 0}, turn_id="turn-1",
    )
    runtime.publisher.publish("reasoning.delta", {"piece": "reasoning survives"})
    runtime.publisher.publish("content.delta", {"piece": "complete streamed response"})
    runtime.publisher.publish("tool.planned", {"call_id": "call_1", "name": "read"})
    for number in range(3):
        runtime.publisher.publish("system.notice", {"text": str(number)})

    handle = SessionHandle(runtime)
    snapshot = handle.snapshot()

    assert snapshot["active_turn"]["run_id"] == run.run_id
    assert snapshot["active_turn"]["prompt"] == "active goal"
    assert snapshot["active_turn"]["reasoning"] == ""
    assert [item.get("text") for item in snapshot["timeline"][:3]] == [
        "active goal", "reasoning survives", "complete streamed response",
    ]
    assert snapshot["active_turn"]["content"] == ""
    assert snapshot["active_turn"]["segment"] == 1
    assert snapshot["active_turn"]["tools"][0]["call_id"] == "call_1"
    assert snapshot["active_turn"]["tools"][0]["name"] == "read"
    assert runtime.publisher.replay(runtime.publisher.stream_id, 0) is None
    assert snapshot["last_seq"] == runtime.publisher.latest_seq
    handle.close()


def test_history_projects_run_owned_artifacts_after_event_cache_eviction(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    runtime = _fake_runtime("artifact-history", tmp_path)
    session = Session.create("goal", tmp_path, session_id="artifact-history")
    session.begin_user_turn("deliver a report")
    session.append_message({"role": "user", "content": "deliver a report"})
    session.record_assistant_turn(
        "", {}, "tool_calls", [ToolCall("make_report", {}, "report-call")],
    )
    session.record_tool_execution(
        "report-call",
        ToolResult.success(
            {"message": "created"},
            artifacts=(ArtifactRef(
                "artifact-report", "text/markdown", "report.md", 12,
                "", "report-call", "artifact-report",
            ),),
        ),
    )
    session.record_assistant_turn(
        "report delivered", {"final_answer": "report delivered"}, "final",
    )
    run = session.active_run()
    assert run is not None
    run.finish("completed", result="report delivered")
    runtime.session_state = session

    handle = SessionHandle(runtime)
    history = handle.snapshot()["history"]

    assert history[0]["tools"][0]["artifacts"] == [{
        "id": "artifact-report", "media_type": "text/markdown",
        "name": "report.md", "size": 12, "run_id": "",
        "call_id": "report-call",
    }]
    assert "storage_path" not in history[0]["tools"][0]["artifacts"][0]
    handle.close()


def test_separate_session_workers_execute_in_parallel(monkeypatch, tmp_path):
    barrier = threading.Barrier(2)
    completed = threading.Event()
    lock = threading.Lock()
    seen = []

    def process(rt, event_type, payload):
        if event_type == "EXIT":
            return True
        barrier.wait(timeout=1)
        with lock:
            seen.append(rt.session_state.session_id)
            if len(seen) == 2:
                completed.set()
        rt.agent_idle.set()
        return False

    monkeypatch.setattr(handle_module, "process_session_event", process)
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    first = SessionHandle(_fake_runtime("first", tmp_path))
    second = SessionHandle(_fake_runtime("second", tmp_path))

    first.submit("one", "command-one")
    second.submit("two", "command-two")

    assert completed.wait(timeout=2)
    assert set(seen) == {"first", "second"}
    first.close()
    second.close()


def test_one_session_processes_submitted_turns_fifo(monkeypatch, tmp_path):
    seen = []
    done = threading.Event()

    def process(rt, event_type, payload):
        if event_type == "EXIT":
            return True
        seen.append(payload["prompt"])
        if len(seen) == 2:
            done.set()
        return False

    monkeypatch.setattr(handle_module, "process_session_event", process)
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    handle = SessionHandle(_fake_runtime("fifo", tmp_path))

    handle.submit("first", "command-one")
    handle.submit("second", "command-two")

    assert done.wait(timeout=2)
    assert seen == ["first", "second"]
    handle.close()


def test_manager_rejects_capacity_and_duplicate_resume_without_blocking_idle_local(tmp_path):
    args = argparse.Namespace()
    manager = RuntimeManager(tmp_path, capacity=1, base_args=args)
    manager.directory._sessions["active"] = SimpleNamespace(session_id="active", attached=False, service=None)

    with pytest.raises(RuntimeManagerError, match="busy"):
        manager.create(environment="local")
    manager.directory.capacity = 2
    with pytest.raises(RuntimeManagerError, match="already active"):
        manager.create(resume="active")


def test_duplicate_command_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    handle = SessionHandle(_fake_runtime("dedupe", tmp_path))

    first = handle.submit("run", "same-command")
    second = handle.submit("run", "same-command")

    assert first["payload"]["duplicate"] is False
    assert second["payload"]["duplicate"] is True
    deadline = time.monotonic() + 10
    while handle.runtime.event_queue.qsize() and time.monotonic() < deadline:
        time.sleep(0.005)
    handle.close()


def test_cancel_rejects_queued_turn_before_it_starts(monkeypatch, tmp_path):
    first_started = threading.Event()
    release_first = threading.Event()
    seen: list[str] = []

    def process(rt, event_type, payload):
        if event_type == "EXIT":
            return True
        seen.append(payload["prompt"])
        if len(seen) == 1:
            first_started.set()
            release_first.wait(timeout=2)
        return False

    monkeypatch.setattr(handle_module, "process_session_event", process)
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    handle = SessionHandle(_fake_runtime("cancel-queue", tmp_path))
    handle.submit("first", "command-one")
    assert first_started.wait(timeout=1)
    handle.submit("second", "command-two")
    kept = handle.cancel("stop-current")
    assert kept["payload"]["cancelled_queued"] == 0
    cancelled = handle.cancel_all("cancel-command")
    assert cancelled["payload"]["cancelled_queued"] == 1
    release_first.set()

    deadline = time.monotonic() + 10
    while not any(
        event.type == "command.rejected" and event.payload.get("command_id") == "command-two"
        for event in handle.publisher.retained_events()
    ) and time.monotonic() < deadline:
        time.sleep(0.005)

    assert seen == ["first"]
    handle.close()


def test_cancel_queued_removes_only_target_instruction(monkeypatch, tmp_path):
    first_started = threading.Event()
    release_first = threading.Event()
    seen: list[str] = []

    def process(rt, event_type, payload):
        if event_type == "EXIT":
            return True
        seen.append(payload["prompt"])
        if payload["prompt"] == "first":
            first_started.set()
            release_first.wait(timeout=2)
        return False

    monkeypatch.setattr(handle_module, "process_session_event", process)
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    handle = SessionHandle(_fake_runtime("cancel-one", tmp_path))
    handle.submit("first", "command-one")
    assert first_started.wait(timeout=1)
    handle.submit("second", "command-two")
    handle.submit("third", "command-three")

    cancelled = handle.cancel_queued("cancel-second", "command-two")
    assert cancelled["type"] == "command.accepted"
    assert handle.snapshot()["queued_commands"] == [
        {"command_id": "command-three", "prompt": "third"}
    ]
    release_first.set()

    deadline = time.monotonic() + 10
    while len(seen) < 2 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert seen == ["first", "third"]
    handle.close()


def _handle_with_model(monkeypatch, tmp_path, *, model="first", idle=True, store=None):
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    runtime = _fake_runtime("model-session", tmp_path)
    llm = SimpleNamespace(model=model)
    runtime.llm = llm
    runtime.agent = SimpleNamespace(llm=llm, checkpoint_store=store)
    runtime.session_state.model_name = model
    if idle:
        runtime.agent_idle.set()
    else:
        runtime.agent_idle.clear()
    return SessionHandle(runtime), llm


def test_set_model_updates_llm_and_session(monkeypatch, tmp_path):
    handle, llm = _handle_with_model(monkeypatch, tmp_path)
    summary = handle.set_model("second")
    assert llm.model == "second"
    assert handle.runtime.session_state.model_name == "second"
    assert summary["model"] == "second"
    changed = [event for event in handle.publisher.retained_events() if event.type == "session.status_changed"]
    assert changed[-1].payload == {"session_id": handle.session_id, "model": "second"}
    handle.close()


def test_set_model_rejects_empty_and_running_turn(monkeypatch, tmp_path):
    idle, _llm = _handle_with_model(monkeypatch, tmp_path)
    with pytest.raises(RuntimeManagerError, match="cannot be empty"):
        idle.set_model("  ")
    idle.close()

    running, llm = _handle_with_model(monkeypatch, tmp_path, idle=False)
    with pytest.raises(RuntimeManagerError, match="while turn is running"):
        running.set_model("second")
    assert llm.model == "first"
    running.close()


def test_set_model_rolls_back_on_checkpoint_failure(monkeypatch, tmp_path):
    class BoomStore:
        def save(self, _state):
            raise RuntimeError("disk full")

    handle, llm = _handle_with_model(monkeypatch, tmp_path, store=BoomStore())
    with pytest.raises(RuntimeManagerError, match="checkpoint failed: disk full"):
        handle.set_model("second")
    assert llm.model == "first"
    assert handle.runtime.session_state.model_name == "first"
    handle.close()


def test_effort_is_kept_with_the_session_and_used_by_its_models(monkeypatch, tmp_path):
    saved = []
    store = SimpleNamespace(save=lambda state: saved.append(state.reasoning_effort))
    handle, llm = _handle_with_model(monkeypatch, tmp_path, model="openai/gpt-6-luna", store=store)
    llm.plan_client = SimpleNamespace(reasoning_effort="default")
    summary = handle.set_effort(" High ")
    assert (summary["reasoning_effort"], summary["takes_effort"]) == ("high", True)
    assert llm.reasoning_effort == llm.plan_client.reasoning_effort == "high"
    assert saved == ["high"]
    with pytest.raises(RuntimeManagerError, match="must be one of"):
        handle.set_effort("extreme")
    handle.set_model("deepseek-chat")
    assert handle.summary()["takes_effort"] is False
    changed = [event.payload for event in handle.publisher.retained_events() if event.type == "session.status_changed"]
    assert {"session_id": handle.session_id, "reasoning_effort": "high"} in changed
    handle.close()


def test_a_refused_effort_changes_nothing(monkeypatch, tmp_path):
    def boom(_state):
        raise RuntimeError("disk full")

    handle, llm = _handle_with_model(monkeypatch, tmp_path, store=SimpleNamespace(save=boom))
    with pytest.raises(RuntimeManagerError, match="disk full"):
        handle.set_effort("high")
    assert handle.runtime.session_state.reasoning_effort is None
    assert not hasattr(llm, "reasoning_effort")
    handle.close()
    running, _llm = _handle_with_model(monkeypatch, tmp_path, idle=False)
    with pytest.raises(RuntimeManagerError, match="while turn is running"):
        running.set_effort("high")
    running.close()


def test_manager_set_model_missing_session_is_404(tmp_path):
    manager = RuntimeManager(tmp_path, capacity=1, base_args=argparse.Namespace())
    with pytest.raises(RuntimeManagerError, match="not found") as exc_info:
        manager.set_model("missing", "gpt-4o")
    assert exc_info.value.status_code == 404


def _without_model_keys(monkeypatch):
    """No API key in the environment, so the picker has no catalog presets."""
    from wright.application.composition import runtime as assembly
    from wright.domain.model.llm.providers import ProviderRegistry

    monkeypatch.setattr(assembly, "load_env", lambda: None)
    for name in ProviderRegistry().key_envs():
        monkeypatch.delenv(name, raising=False)


def test_project_exposes_configured_models_not_a_hardcoded_default(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("WRIGHT_MODELS", raising=False)
    _without_model_keys(monkeypatch)
    manager = RuntimeManager(tmp_path, capacity=1, base_args=argparse.Namespace(model=None))

    empty = manager.project()
    assert empty["default_model"] == ""
    assert empty["models"] == []

    monkeypatch.setenv("OPENAI_MODEL", "deepseek-v4-pro")
    monkeypatch.setenv("WRIGHT_MODELS", "deepseek-v4-pro,deepseek-flash")
    configured = manager.project()
    assert configured["default_model"] == "deepseek-v4-pro"
    # Without a key none of them can be used, so the picker offers none, as Settings does.
    assert configured["models"] == []
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    assert manager.project()["models"] == ["deepseek-v4-pro", "deepseek-flash"]

    cli_manager = RuntimeManager(
        tmp_path, capacity=1, base_args=argparse.Namespace(model="cli-model")
    )
    overridden = cli_manager.project()
    assert overridden["default_model"] == "cli-model"
    # The model a session starts with is shown on its own; the list holds only usable models.
    assert overridden["models"] == ["deepseek-v4-pro", "deepseek-flash"]


def test_create_without_a_provider_key_is_a_recoverable_error(monkeypatch, tmp_path):
    _without_model_keys(monkeypatch)
    manager = RuntimeManager(tmp_path, capacity=1, base_args=argparse.Namespace())
    try:
        with pytest.raises(RuntimeManagerError, match="DEEPSEEK_API_KEY") as error:
            manager.create(environment="local", model="deepseek-v4-flash")
        assert error.value.status_code == 409
        assert manager.list_sessions() == []
    finally:
        manager.shutdown()


def test_project_offers_catalog_presets_of_providers_with_a_key(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("WRIGHT_MODELS", raising=False)
    _without_model_keys(monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    manager = RuntimeManager(tmp_path, capacity=1, base_args=argparse.Namespace(model=None))

    assert manager.project()["models"] == ["deepseek-v4-pro", "deepseek-flash"]

    monkeypatch.setenv("WRIGHT_MODELS", "deepseek-flash")
    assert manager.project()["models"] == ["deepseek-flash"]
    # A configured name no provider serves is not offered.
    monkeypatch.setenv("WRIGHT_MODELS", "my-model")
    assert manager.project()["models"] == []


def test_closed_local_session_can_be_replaced_without_losing_its_schedules(monkeypatch, tmp_path):
    from tests.responses import response
    from wright.application.composition import runtime as assembly

    class Model:
        model = "offline"
        transport_name = "chat"
        context_limit = 128_000

        def __call__(self, *_args, **_kwargs):
            yield response(content="done")

    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    # Not a catalog model: it needs a provider that lists it, as a real one would.
    use_local_provider(monkeypatch, models=("offline",))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assembly, "load_env", lambda: None)
    monkeypatch.setattr(assembly, "LLMClient", lambda **_: Model())
    monkeypatch.setattr("wright.application.composition.project_mcp.load_mcp_configs", lambda *_args, **_options: [])
    monkeypatch.setattr(assembly, "optional_knowledge_tools", lambda *args, **kwargs: [])
    monkeypatch.setattr(assembly, "load_lifecycle_manager", lambda *a, **k: LifecycleManager("test"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = RuntimeManager(workspace, base_args=argparse.Namespace())
    try:
        first = manager.create(environment="local")
        first_id = first.runtime.session_state.session_id
        host = first.runtime.application_host
        first_store = first.runtime.autonomy_store
        auto = first_store.create_job(
            name="retained", prompt="work", trigger=TriggerSpec(type="once", run_at=time.time() + 3600),
        )
        manager.close(first_id)
        second = manager.create(environment="local")
        second_id = second.runtime.session_state.session_id
        assert second.runtime.application_host is host
        assert second.runtime.autonomy_store.session_id == second_id
        assert [job.id for job in second.runtime.autonomy_store.list_jobs().records] == [auto.id]
        assert first_store.get_job(auto.id).session_id == first_id
        second_store = second.runtime.autonomy_store
        manager.close(second_id)
        restored = manager.create(resume=first_id)
        assert restored.runtime.application_host is host
        assert restored.runtime.autonomy_store is first_store
        assert restored.runtime.autonomy_store.list_jobs().records[0].id == auto.id
        assert len(manager.directory._hosts) == 1
    finally:
        manager.shutdown()
    assert first_store.closed and second_store.closed


def test_a_conversation_can_begin_with_blocks_of_its_own(monkeypatch, tmp_path):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    use_local_provider(monkeypatch, models=("offline",))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = RuntimeManager(workspace, base_args=argparse.Namespace())
    try:
        handle = manager.create(environment="local", work="ask", blocks=["plan"])
        view = handle.blocks()
        assert handle.submit_error is None and handle.summary()["work"] == "ask"
        assert view["chosen"] == ["plan"] and view["own"]
        # What it goes back to is what its preset has.
        assert "web" in view["usual"] and handle.set_blocks(None)["chosen"] == view["usual"]
        assert manager.create(environment="local", blocks=["no-such-block"]).submit_error
    finally:
        manager.shutdown()


def test_reasoning_snapshot_preserves_order_without_duplicating_committed_steps(monkeypatch, tmp_path):
    monkeypatch.setattr(handle_module, "shutdown_runtime", lambda runtime: None)
    runtime = _fake_runtime("reasoning-order", tmp_path)
    session = Session.create("repeat", tmp_path, session_id="reasoning-order")
    session.begin_user_turn("repeat")
    session.append_user_message("repeat")
    session.record_assistant_turn("Earlier answer", {}, "final")
    session.mark_completed()
    runtime.session_state = session
    publisher = runtime.publisher
    start = len(session.message_records)
    publisher.publish("turn.started", {"prompt": "repeat", "message_index": start}, turn_id="turn-2")
    session.begin_user_turn("repeat")
    session.append_user_message("repeat")
    publisher.publish("reasoning.delta", {"piece": "Before tool"})
    call = ToolCall("read", {"path": "note.md"}, "call-1")
    session.record_assistant_turn("", {}, "tool_calls", [call], assistant_message={
        "role": "assistant", "content": "", "reasoning": "Before tool",
        "tool_calls": [{"id": call.id}],
    })
    publisher.publish("tool.planned", {"call_id": call.id, "name": call.name, "arguments": call.arguments})
    artifact = ArtifactRef("art-1", "text/plain", "note.md", 13, storage_path="private/note.md")
    result = ToolResult.success(
        "file contents", summary="Read note", content=({"type": "text", "text": "file contents"},),
        artifacts=(artifact,), retention="instruction", retention_key="note",
    )
    session.record_tool_execution(call.id, result)
    publisher.publish("tool.finished", {
        "call_id": call.id, "name": call.name, "arguments": call.arguments, **result.to_dict(),
    })
    publisher.publish("session.status_changed", {"session_id": publisher.session_id, "turn_signal": "model_turn_started"})
    publisher.publish("reasoning.delta", {"piece": "After tool"})
    handle = SessionHandle(runtime)
    captured = handle.snapshot()
    assert [item.get("text", item.get("call_id")) for item in captured["timeline"]] == [
        "repeat", "Earlier answer", "repeat", "Before tool", "call-1", "After tool",
    ]
    assert captured["active_turn"]["segment"] == 1
    expected_result = {**result.to_dict(), "artifacts": [
        {key: value for key, value in artifact.to_dict().items() if key != "storage_path"},
    ]}
    captured_tool = next(item for item in captured["timeline"] if item.get("call_id") == call.id)
    assert captured_tool["phase"] == "succeeded"
    assert captured_tool["result"] == expected_result
    publisher.publish("reasoning.delta", {"piece": " continued"})
    assert captured["timeline"][-1]["text"] == "After tool"
    publisher.publish("content.final", {"content": "Done"})
    session.record_assistant_turn("Done", {}, "final", assistant_message={
        "role": "assistant", "content": "Done", "reasoning": "After tool continued",
    })
    session.mark_completed()
    publisher.publish("turn.completed", {}, turn_id="turn-2")
    finished = handle.snapshot()
    assert finished["active_turn"] is None
    finished_tool = next(item for item in finished["timeline"] if item.get("call_id") == call.id)
    assert finished_tool["phase"] == captured_tool["phase"]
    assert finished_tool["result"] == captured_tool["result"]
    assert [item.get("text", item.get("call_id")) for item in finished["timeline"]] == [
        "repeat", "Earlier answer", "repeat", "Before tool", "call-1", "After tool continued", "Done",
    ]
    handle.close()


@pytest.fixture
def offline_manager(monkeypatch, tmp_path):
    """Use the real directory/checkpoint/service chain without a provider call."""
    from tests.responses import response
    from wright.application.composition import runtime as assembly

    calls = []

    class Model:
        model = "offline"
        transport_name = "chat"
        context_limit = 128_000

        def __call__(self, *_args, **_kwargs):
            if _kwargs.get("response_format") == {"type": "json_object"}:
                calls.append("extraction")
                yield response(content='{"declined":[],"facts":[]}')
                return
            calls.append("model")
            yield response(content="offline response")

    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    # Not a catalog model: it needs a provider that lists it, as a real one would.
    use_local_provider(monkeypatch, models=("offline",))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assembly, "load_env", lambda: None)
    monkeypatch.setattr(assembly, "LLMClient", lambda **_: Model())
    monkeypatch.setattr("wright.application.composition.project_mcp.load_mcp_configs", lambda *_args, **_options: [])
    monkeypatch.setattr(assembly, "optional_knowledge_tools", lambda *args, **kwargs: [])
    monkeypatch.setattr(assembly, "load_lifecycle_manager", lambda *a, **k: LifecycleManager("test"))
    root = tmp_path / "project"
    root.mkdir()
    manager = RuntimeManager(root, capacity=1, base_args=argparse.Namespace())
    yield manager, calls
    manager.shutdown()


def _wait_completed(handle, command_id):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        record = handle.command_status(command_id)
        if record["status"] == "completed" and handle.service.is_evictable():
            return
        time.sleep(0.005)
    pytest.fail(f"command did not complete: {command_id}")


def test_history_resumes_same_conversation_and_only_executes_after_send(offline_manager):
    manager, calls = offline_manager
    original = manager.create(environment="local")
    session_id = original.session_id
    original.submit("remember this context", "first-command")
    _wait_completed(original, "first-command")
    original_state = original.runtime.session_state
    manager.close(session_id)
    preview = manager.preview(session_id)
    assert preview["session"]["active"] is False
    assert calls == ["model", "extraction"]  # Closing flushes the outstanding turn.
    # The saved request breakdown must reach the read-only preview, or the
    # Context panel reports the session as having no statistics.
    saved_breakdown = dict(preview["context_breakdown"])
    # The per-request trend is saved with the checkpoint and comes back with it.
    assert saved_breakdown.pop("history") == original_state.context_history
    assert original_state.context_history
    assert saved_breakdown == (original_state.request_context_breakdown or None)

    restored = manager.create(resume=session_id, client_request_id="resume-from-history")
    assert restored.session_id == session_id
    assert restored.runtime.session_state.environment == original_state.environment
    assert restored.runtime.session_state.workspace_dir == original_state.workspace_dir
    assert restored.runtime.session_state.authorization.permission_mode == original_state.authorization.permission_mode
    assert "remember this context" in str(restored.snapshot()["timeline"])
    assert "offline response" in str(restored.snapshot()["timeline"])
    assert calls == ["model", "extraction"]  # Opening is never an implicit model turn.

    restored.submit("continue this conversation", "second-command")
    restored.submit("continue this conversation", "second-command")
    _wait_completed(restored, "second-command")
    assert calls == ["model", "extraction", "model"]
    assert {row["session_id"] for row in manager.list_sessions()} == {session_id}


def test_repeated_and_concurrent_web_resume_reuses_one_live_session_at_capacity(offline_manager):
    from concurrent.futures import ThreadPoolExecutor

    manager, calls = offline_manager
    original = manager.create(environment="local")
    session_id = original.session_id
    assert manager.create(resume=session_id, client_request_id="other-tab") is original
    assert not original.closed
    manager.close(session_id)

    barrier = threading.Barrier(2)

    def resume(request_id):
        barrier.wait(timeout=2)
        return manager.create(resume=session_id, client_request_id=request_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(resume, name) for name in ("tab-a", "tab-b")]
        first, second = [future.result(timeout=5) for future in futures]
    assert first is second
    assert first.session_id == session_id
    assert len(manager.directory._sessions) == 1
    assert not first.closed
    assert calls == []


def test_images_of_a_session_that_is_only_looked_at(offline_manager, tmp_path):
    from tests.test_attachments import _png_bytes
    from wright.core.paths import artifact_dir
    from wright.domain.model.session import ToolExecutionRecord
    from wright.infrastructure.storage.artifacts import ArtifactStore

    manager, _calls = offline_manager
    handle = manager.create(environment="local")
    session_id, session = handle.session_id, handle.runtime.session_state
    pasted = handle.upload_attachment("mine.png", _png_bytes())["id"]
    handle.submit("look at this", "look", [pasted])
    _wait_completed(handle, "look")
    ref = ArtifactStore(artifact_dir(manager.project_root)).register_bytes(
        _png_bytes(), name="shot.png", media_type="image/png", run_id="r", call_id="c")
    session.tool_executions["c"] = ToolExecutionRecord(
        ToolCall("read", {}, "c"), ToolResult.success({}, artifacts=(ref,)), 1, "succeeded")
    manager.directory.checkpoints.save(session)
    manager.close(session_id)

    shot = manager.session_file(session_id, "artifact_file", ref.id)
    assert Path(shot["path"]).read_bytes() == _png_bytes() and shot["filename"] == "shot.png"
    assert Path(manager.session_file(session_id, "attachment_file", pasted)["path"]).is_file()
    assert manager.session_file(session_id, "attachment_thumbnail", pasted)["media_type"] == "image/webp"
    # Looking opens nothing, and a file is only found in the session it belongs to.
    assert manager.directory.active(session_id) is None
    for wanted in ((session_id, "artifact_file", "artifact_other"), ("nobody", "artifact_file", ref.id)):
        with pytest.raises(RuntimeManagerError) as error:
            manager.session_file(*wanted)
        assert error.value.status_code == 404


def test_all_project_history_has_stable_owners_and_explicit_actions_ignore_ui_selection(offline_manager, tmp_path):
    from wright.core.paths import project_id

    manager, calls = offline_manager
    launch = manager.create(environment="local")
    manager.close(launch.session_id)
    other_root = tmp_path / "other"
    other_root.mkdir()
    other_id = manager.register_workspace(str(other_root))["project_id"]
    other = manager.create_in_workspace(other_id, environment="local", model=None, prompt=None, resume=None)
    manager.close(other.session_id)
    manager.workspaces()  # Ensure launch project is registered for this test's explicit owner calls.
    launch_id = project_id(manager.project_root)
    manager.register_workspace(str(manager.project_root))
    manager.select_workspace(launch_id)

    rows = manager.list_sessions(all_projects=True)
    assert {(row["session_id"], row["project_id"], row["project_root"]) for row in rows} == {
        (launch.session_id, launch_id, str(manager.project_root)),
        (other.session_id, other_id, str(other_root)),
    }
    assert [row["session_id"] for row in manager.list_sessions()] == [launch.session_id]
    preview = manager.preview(other.session_id, registered_id=other_id)
    assert preview["session"]["project_id"] == other_id
    assert preview["session"]["project_root"] == str(other_root)
    manager.relabel(other.session_id, "Other project task", registered_id=other_id)
    assert manager.preview(other.session_id, registered_id=other_id)["session"]["user_goal"] == "Other project task"
    with pytest.raises(RuntimeManagerError) as error:
        manager.preview(other.session_id, registered_id=launch_id)
    assert error.value.status_code == 404
    restored = manager.create_in_workspace(other_id, environment=None, model=None, prompt=None, resume=other.session_id)
    assert restored.snapshot()["session"]["project_id"] == other_id
    assert restored.runtime.session_state.project_root == other_root
    assert calls == []


def test_open_session_listing_carries_when_it_was_last_talked_in(offline_manager):
    # The sidebar sorts and labels sessions by talked_at; an open session
    # without it showed no time and could not be ordered among closed ones.
    manager, _calls = offline_manager
    session = manager.create(environment="local")
    session.submit("save a checkpoint", "save-command")
    _wait_completed(session, "save-command")

    row = next(item for item in manager.list_sessions() if item["session_id"] == session.session_id)
    assert row["active"] is True
    assert row["talked_at"]


def test_a_conversation_on_the_workbench_is_in_no_list_and_does_not_outlive_the_next_one(offline_manager):
    manager, _ = offline_manager
    trial = manager.create(prompt="try it", command_id="t1", trial=True)
    _wait_completed(trial, "t1")
    listed = [row["session_id"] for row in manager.list_sessions()]
    assert trial.session_id not in listed
    # As a process leaves it that stops while the page is open.
    manager.close(trial.session_id)
    checkpoints = manager.directory.checkpoints
    assert checkpoints.trial_session_ids() == [trial.session_id]
    assert not manager.list_sessions() and checkpoints.latest_session_id() is None

    again = manager.create(prompt="try again", command_id="t2", trial=True)
    _wait_completed(again, "t2")
    assert checkpoints.trial_session_ids() == [again.session_id]


def test_worktree_history_restores_its_original_directory_and_missing_tree_stays_read_only(offline_manager):
    import shutil
    import subprocess

    manager, calls = offline_manager
    for args in (("init",), ("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "Initial")):
        subprocess.run(["git", "-C", str(manager.project_root), *args], check=True, capture_output=True)
    original = manager.create(environment="worktree")
    session_id = original.session_id
    worktree = original.runtime.session_state.workspace_dir
    assert worktree != manager.project_root
    original_branch = original.runtime.session_state.branch_name
    manager.close(session_id)
    restored = manager.create(resume=session_id)
    assert restored.session_id == session_id
    assert restored.runtime.session_state.workspace_dir == worktree
    assert restored.runtime.session_state.branch_name == original_branch
    assert restored.runtime.session_state.environment == "worktree"
    manager.close(session_id)
    shutil.rmtree(worktree)
    preview = manager.preview(session_id)
    assert preview["session"]["recoverable"] is False
    with pytest.raises(RuntimeManagerError, match="execution directory is no longer available") as error:
        manager.create(resume=session_id)
    assert error.value.status_code == 409
    assert not worktree.exists()
    assert calls == []


def test_missing_registered_project_reports_a_recoverable_owner_error(offline_manager, tmp_path):
    manager, calls = offline_manager
    missing = tmp_path / "removed-project"
    missing.mkdir()
    owner = manager.register_workspace(str(missing))["project_id"]
    missing.rmdir()
    with pytest.raises(RuntimeManagerError, match="workspace does not exist") as error:
        manager.preview("saved", registered_id=owner)
    assert error.value.status_code == 409
    assert calls == []


def _user_ids(handle):
    return [
        item["id"] for item in handle.snapshot()["timeline"]
        if item["kind"] == "text" and item.get("role") == "user"
    ]


def _texts(handle):
    return [item["text"] for item in handle.snapshot()["timeline"] if item["kind"] == "text"]


def test_rewind_resends_the_original_message_after_dropping_its_turn(offline_manager):
    manager, calls = offline_manager
    handle = manager.create(environment="local")
    handle.submit("first", "c1")
    _wait_completed(handle, "c1")
    handle.submit("second", "c2")
    _wait_completed(handle, "c2")
    second = _user_ids(handle)[1]

    handle.rewind(second, "c3")
    _wait_completed(handle, "c3")

    assert _texts(handle) == ["first", "offline response", "second", "offline response"]
    assert _user_ids(handle)[1] != second
    assert calls == ["model"] * 3
    state = handle.runtime.session_state
    assert [run.goal for run in state.runs.values()] == ["first", "second"]
    assert set(state.semantic_extract_receipts) == set(state.runs)
    # The rewound history is what a resumed session sees.
    manager.close(handle.session_id)
    assert _texts(manager.create(resume=handle.session_id)) == _texts(handle)


def test_rewind_discards_the_memory_of_the_dropped_turns(offline_manager, monkeypatch):
    manager, _calls = offline_manager
    handle = manager.create(environment="local")
    for index, text in enumerate(["first", "second", "third"], 1):
        handle.submit(text, f"c{index}")
        _wait_completed(handle, f"c{index}")
    state = handle.runtime.session_state
    dropped = [run.root_run_id or run.run_id for run in list(state.runs.values())[1:]]
    seen = []
    monkeypatch.setattr(handle.runtime.agent.memory, "discard_turns", lambda _state, roots: seen.append(sorted(roots)))

    handle.rewind(_user_ids(handle)[1], "c4")
    _wait_completed(handle, "c4")

    assert seen == [sorted(dropped)]


def test_rewind_can_replace_the_message_text(offline_manager):
    manager, _calls = offline_manager
    handle = manager.create(environment="local")
    handle.submit("first", "c1")
    _wait_completed(handle, "c1")

    handle.rewind(_user_ids(handle)[0], "c2", "first, edited")
    _wait_completed(handle, "c2")

    assert _texts(handle) == ["first, edited", "offline response"]


def test_rewind_restores_files_only_when_asked_and_refuses_a_stale_list(offline_manager, monkeypatch):
    from tests.responses import response
    from wright.application.composition import runtime as assembly

    class Writer:
        """Writes a.txt once per turn, then answers."""

        model, transport_name, context_limit, count = "offline", "chat", 128_000, 0

        def __call__(self, messages, **kwargs):
            if kwargs.get("response_format") == {"type": "json_object"}:
                yield response(content='{"declined":[],"facts":[]}')
            elif messages[-1]["role"] == "tool":
                yield response(content="done")
            else:
                Writer.count += 1
                yield response(calls=[{"id": f"call_{Writer.count}", "name": "write", "arguments": {
                    "file": "a.txt", "content": f"turn {Writer.count}\n"}}])

    monkeypatch.setattr(assembly, "LLMClient", lambda **_: Writer())
    manager, _calls = offline_manager
    handle = manager.create(environment="local")
    handle.service.set_execution_policy(permission_mode="acceptEdits")
    path = handle.runtime.project_context.execution_root / "a.txt"
    for index in (1, 2):
        handle.submit(f"go {index}", f"c{index}")
        _wait_completed(handle, f"c{index}")
    assert path.read_text() == "turn 2\n"

    second = _user_ids(handle)[1]
    plan = handle.rewind_files(second)
    assert plan["files"] == [{"path": "a.txt", "action": "restore", "reason": ""}]
    seen = []
    submit = handle.service.submit
    monkeypatch.setattr(handle.service, "submit", lambda *a, **k: (seen.append(path.read_text()), submit(*a, **k))[1])
    path.write_text("by hand\n")
    with pytest.raises(RuntimeManagerError, match="changed since"):
        handle.rewind(second, "c3", files_revision=plan["revision"])
    assert _user_ids(handle)[1] == second and path.read_text() == "by hand\n"
    path.write_text("turn 2\n")

    handle.rewind(second, "c4", files_revision=plan["revision"])
    _wait_completed(handle, "c4")
    path.write_text("later\n")
    handle.rewind(_user_ids(handle)[1], "c5")
    _wait_completed(handle, "c5")

    # Before each resend: restored the first time, left alone the second.
    assert seen == ["turn 1\n", "later\n"]


def test_rewind_rejects_unknown_messages_and_empty_edits(offline_manager):
    manager, _calls = offline_manager
    handle = manager.create(environment="local")
    handle.submit("first", "c1")
    _wait_completed(handle, "c1")
    with pytest.raises(RuntimeManagerError, match="not found"):
        handle.rewind("msg_999", "c2")
    with pytest.raises(RuntimeManagerError, match="empty"):
        handle.rewind(_user_ids(handle)[0], "c3", "  ")
    assert _texts(handle) == ["first", "offline response"]


def test_fork_opens_a_new_session_with_history_up_to_the_chosen_turn(offline_manager):
    manager, calls = offline_manager
    source = manager.create(environment="local")
    source.submit("first", "c1")
    _wait_completed(source, "c1")
    source.submit("second", "c2")
    _wait_completed(source, "c2")
    first_reply = next(
        item["id"] for item in source.snapshot()["timeline"]
        if item["kind"] == "text" and item.get("role") == "assistant"
    )
    source_id = source.session_id

    fork = manager.fork(source_id, first_reply)

    assert fork.session_id != source_id
    assert _texts(fork) == ["first", "offline response"]
    fork.submit("branch", "c3")
    _wait_completed(fork, "c3")
    assert _texts(fork) == ["first", "offline response", "branch", "offline response"]
    # Capacity eviction closes the source and extracts both turns once.
    assert calls == ["model", "model", "extraction", "model"]
    assert len(fork.runtime.session_state.semantic_extract_receipts) == 1
    original = manager.preview(source_id)
    assert [item["text"] for item in original["timeline"] if item["kind"] == "text"] == [
        "first", "offline response", "second", "offline response",
    ]


def test_fork_of_a_missing_session_is_404(offline_manager):
    manager, _calls = offline_manager
    with pytest.raises(RuntimeManagerError) as error:
        manager.fork("missing")
    assert error.value.status_code == 404


def test_idle_sessions_show_the_next_request_and_running_ones_the_request_in_flight(offline_manager):
    manager, _calls = offline_manager
    handle = manager.create(environment="local")
    handle.submit("remember this context", "first-command")
    _wait_completed(handle, "first-command")
    state = handle.runtime.session_state
    state.request_context_breakdown = {"total": 1, "categories": [], "note": "sent"}
    idle = handle.snapshot()["context_breakdown"]
    assert idle["preview"] is True
    assert {item["id"] for item in idle["categories"]} >= {"system_prompt", "user", "assistant"}

    handle.runtime.agent_idle.clear()
    try:
        assert handle.snapshot()["context_breakdown"]["note"] == "sent"
    finally:
        handle.runtime.agent_idle.set()


def test_archived_session_leaves_the_list_and_can_be_restored(offline_manager):
    # Archive used to clean the worktree only; the checkpoint stayed in the
    # main list, so the action looked like it did nothing.
    manager, _calls = offline_manager
    session = manager.create(environment="local")
    session_id = session.session_id
    # A schedule of the project keeps its host busy, which is no reason to keep the session.
    session.runtime.autonomy_store.create_job(
        name="hourly", prompt="work", trigger=TriggerSpec(type="interval", every_seconds=3600),
    )
    manager.close(session_id)

    manager.archive(session_id)
    assert session_id not in {row["session_id"] for row in manager.list_sessions()}
    archived = manager.list_sessions(archived=True)
    assert [row["session_id"] for row in archived] == [session_id]
    assert archived[0]["archived"] is True

    manager.unarchive(session_id)
    assert session_id in {row["session_id"] for row in manager.list_sessions()}
    assert manager.list_sessions(archived=True) == []


def test_resuming_an_archived_session_restores_it(offline_manager):
    manager, _calls = offline_manager
    session = manager.create(environment="local")
    session_id = session.session_id
    manager.close(session_id)
    manager.archive(session_id)

    manager.create(resume=session_id, client_request_id="resume-archived")
    manager.close(session_id)
    assert session_id in {row["session_id"] for row in manager.list_sessions()}


def test_delete_removes_the_session_and_its_stored_data(offline_manager):
    from wright.core.paths import attachment_dir, session_dir

    manager, _calls = offline_manager
    session = manager.create(environment="local")
    session_id = session.session_id
    attachments = attachment_dir(manager.project_root) / session_id
    attachments.mkdir(parents=True)
    (attachments / "note.txt").write_text("x")

    manager.delete(session_id)
    assert session_id not in {row["session_id"] for row in manager.list_sessions()}
    assert not (session_dir(manager.project_root) / f"{session_id}.json").exists()
    assert not attachments.exists()
    with pytest.raises(RuntimeManagerError) as error:
        manager.delete(session_id)
    assert error.value.status_code == 404


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_fork_of_a_checkout_session_can_be_released_while_the_original_stays_open(offline_manager, action):
    # A fork of a "This checkout" session works in the same directory as its
    # original. Archive and delete never remove that directory, so the open
    # original must not block them.
    manager, _calls = offline_manager
    manager.directory.capacity = 2
    source = manager.create(environment="local")
    source.submit("first", "c1")
    _wait_completed(source, "c1")
    reply = next(
        item["id"] for item in source.snapshot()["timeline"]
        if item["kind"] == "text" and item.get("role") == "assistant"
    )
    fork = manager.fork(source.session_id, reply)
    assert fork.runtime.project_context.execution_root == source.runtime.project_context.execution_root

    result = getattr(manager, action)(fork.session_id)

    assert result.removed is False
    assert result.retained is True
    assert source.session_id in {row["session_id"] for row in manager.list_sessions() if row["active"]}
    source.submit("still works", "c2")
    _wait_completed(source, "c2")


def _history_client(manager, tmp_path):
    from fastapi.testclient import TestClient

    from wright.interfaces.web.auth import BootstrapAuth
    from wright.interfaces.web.server import create_app

    static = tmp_path / "static"
    static.mkdir(exist_ok=True)
    (static / "index.html").write_text("Wright")
    client = TestClient(create_app(manager, BootstrapAuth("secret"), static_dir=static))
    client.headers["origin"] = "http://testserver"
    assert client.post("/api/v1/auth/exchange", json={"token": "secret"}).status_code == 200
    return client


def test_saved_session_reads_its_files_without_starting_a_runtime(offline_manager, tmp_path):
    manager, calls = offline_manager
    (manager.project_root / "web").mkdir()
    (manager.project_root / "web" / "App.tsx").write_text("export const app = 1;\n")
    session_id = manager.create(environment="local").session_id
    manager.close(session_id)
    client = _history_client(manager, tmp_path)
    base = f"/api/v1/sessions/{session_id}"

    assert client.get(f"{base}/file?path=web/App.tsx").json()["content"] == "export const app = 1;\n"
    assert any(item["name"] == "web" for item in client.get(f"{base}/tree").json()["entries"])
    found = client.get(f"{base}/search?q=App&kind=file").json()["results"]
    assert any(item["path"] == "web/App.tsx" for item in found)
    resolved = client.post(f"{base}/resolve-files", json={"candidates": ["App.tsx"]})
    assert resolved.json()["resolved"] == {"App.tsx": "web/App.tsx"}
    owner = runtime_module.project_id(manager.project_root)
    assert client.get(f"{base}/file?path=web/App.tsx&project_id={owner}").status_code == 200
    png = b"\x89PNG\r\n\x1a\n" + bytes(20)
    (manager.project_root / "web" / "chart.png").write_bytes(png)
    (manager.project_root / "drawing.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>")
    shown = client.get(f"{base}/picture?path=web/chart.png&project_id={owner}")
    assert (shown.content, shown.headers["content-type"], shown.headers["cache-control"]) == (png, "image/png", "no-cache")
    drawing = client.get(f"{base}/picture?path=drawing.svg")
    assert drawing.headers["content-type"].startswith("image/svg+xml")
    assert "sandbox" in drawing.headers["content-security-policy"] and "script-src" not in drawing.headers["content-security-policy"]
    for path in ("web/App.tsx", "gone.png", "../outside.png"):
        assert client.get(f"{base}/picture?path={path}").status_code == 404
    with pytest.raises(RuntimeManagerError):
        manager.get(session_id)
    assert calls == []


def test_saved_worktree_reads_its_own_tree_and_never_falls_back_to_the_checkout(offline_manager, tmp_path):
    import shutil
    import subprocess

    manager, calls = offline_manager
    root = manager.project_root
    (root / "App.tsx").write_text("checkout\n")
    for args in (("init",), ("add", "."), ("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "Initial")):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    handle = manager.create(environment="worktree")
    session_id = handle.session_id
    worktree = handle.runtime.session_state.workspace_dir
    (worktree / "App.tsx").write_text("worktree\n")
    manager.close(session_id)
    client = _history_client(manager, tmp_path)
    url = f"/api/v1/sessions/{session_id}/file?path=App.tsx"

    assert client.get(url).json()["content"] == "worktree\n"
    shutil.rmtree(worktree)
    missing = client.get(url)
    assert missing.status_code == 409
    assert "checkout" not in missing.text
    assert client.post(f"/api/v1/sessions/{session_id}/resolve-files", json={"candidates": ["App.tsx"]}).status_code == 409
    assert calls == []


def test_saved_session_with_an_unmanaged_execution_root_is_refused(offline_manager, tmp_path):
    manager, _calls = offline_manager
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside secret")
    session_id = manager.create(environment="local").session_id
    manager.close(session_id)
    store = manager.directory.checkpoints
    saved = store.load(session_id)
    saved.workspace_dir = outside
    store.save(saved)
    client = _history_client(manager, tmp_path)

    refused = client.get(f"/api/v1/sessions/{session_id}/file?path=secret.txt")
    assert refused.status_code == 409
    assert "outside secret" not in refused.text
    assert client.get("/api/v1/sessions/unknown/file?path=secret.txt").status_code == 404


def test_new_session_without_a_choice_starts_on_the_cli_model(tmp_path):
    from wright.application.composition.runtime import RuntimeAssemblyError

    manager = RuntimeManager(tmp_path, capacity=1, base_args=argparse.Namespace(model="cli-model"))
    seen = []

    def assemble(config, **_kwargs):
        seen.append(config.model)
        raise RuntimeAssemblyError("stop")

    manager.directory._assemble = assemble
    for chosen in (None, "picked"):
        with pytest.raises(RuntimeManagerError):
            manager.create(environment="local", model=chosen)

    # The composer shows project()["default_model"]; an unpicked session must start on it.
    assert seen == [manager.project()["default_model"], "picked"]


def test_the_console_lists_and_selects_the_project_it_starts_in(offline_manager, tmp_path):
    """Only the very first console did so: a directory used with -p alone answered 404 for its files and skills."""
    from wright.application.workspace.catalog import WorkspaceCatalog
    from wright.core.paths import project_id

    manager, _ = offline_manager
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    WorkspaceCatalog().open(earlier)
    launched = project_id(manager.project_root)

    listed = manager.workspaces()
    assert listed["selected_project_id"] == launched
    assert {item["project_id"] for item in listed["projects"]} == {launched, project_id(earlier)}

    # What the person changes afterwards stays, and the running project keeps answering.
    manager.select_workspace(project_id(earlier))
    manager.unregister_workspace(launched)
    assert [item["project_id"] for item in manager.workspaces()["projects"]] == [project_id(earlier)]
    assert manager.project_root_for(launched) == manager.project_root


def test_a_conversation_without_a_folder_has_an_empty_one_of_its_own(offline_manager):
    from wright.core.paths import chat_dir

    manager, _ = offline_manager
    assert not any(item["chat"] for item in manager.workspaces()["projects"])
    first, again = manager.register_chat(), manager.register_chat()
    assert first["project_id"] == again["project_id"]
    listed = manager.workspaces()
    assert [item["project_id"] for item in listed["projects"] if item["chat"]] == [first["project_id"]]
    assert listed["selected_project_id"] != first["project_id"]
    assert manager.project_root_for(str(first["project_id"])) == chat_dir() and not any(chat_dir().iterdir())


def test_an_unlisted_project_is_explained_by_its_code(offline_manager):
    from wright.interfaces.web.errors import error_detail

    manager, _ = offline_manager
    with pytest.raises(RuntimeManagerError) as error:
        manager.project_root_for("nowhere")
    assert error.value.status_code == 404
    assert error_detail(error.value)["code"] == "error.project_unlisted"
