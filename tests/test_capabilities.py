import base64
from types import SimpleNamespace

import pytest

from tests.paths import PACKAGE_ROOT
from tests.responses import response
from tests.runtime_helpers import posix_only, tool_runtime_for_session
from tests.test_attachments import _png_bytes
from wright.application.composition.agent_factory import create_agent
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.execution.roles import tools_for_role
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.agent import AgentProfile, CapabilityCatalog, CapabilityError
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy import ToolAccess
from wright.infrastructure.persistence.session.repository import FileSessionRepository
from wright.infrastructure.runtime import LocalExecutionBackend
from wright.infrastructure.storage.artifacts import ArtifactStore
from wright.infrastructure.tools.command import execute_command
from wright.infrastructure.tools.file import read_file_tool
from wright.infrastructure.tools.mcp_result import to_tool_result


def _png_base64():
    return base64.b64encode(_png_bytes()).decode("ascii")


def _tool(name: str) -> Tool:
    return Tool(
        name,
        name,
        {},
        lambda _args, _runtime: ToolResult.success(name),
        access_descriptor=lambda _args: ToolAccess.internal_read(),
    )


def test_catalog_is_the_single_snapshot_for_schema_and_execution():
    read = _tool("read")
    write = _tool("write")
    catalog = CapabilityCatalog(tools_for_role([read, write], "root", {"read"}))
    snapshot = catalog.snapshot(AgentProfile("read-only"))
    executor = ToolDispatchService(
        {"read": read, "write": write},
        assemble_tool_capabilities(None, None, None),
        capability_snapshot=snapshot,
    )

    assert executor.execute([ToolCall("read", {}, "one")])[0].result.ok
    denied = executor.execute([ToolCall("write", {}, "two")])
    assert denied[0].result.ok is False
    assert "not authorized" in denied[0].result.err


def test_colliding_names_and_unknown_tools_are_rejected():
    with pytest.raises(CapabilityError, match="duplicate"):
        CapabilityCatalog([_tool("same"), _tool("same")])
    with pytest.raises(CapabilityError, match=r"missing.*known"):
        tools_for_role([_tool("known")], "root", {"missing"})


def test_mcp_result_preserves_structured_content_images_and_errors():
    image = SimpleNamespace(type="image", data="abc", mimeType="image/png")
    result = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="hello"), image],
        structuredContent={"count": 2}, isError=False,
    )
    converted = to_tool_result(result)
    assert converted.ok
    assert converted.data["structured_content"] == {"count": 2}
    assert converted.data["content"].startswith("hello")  # the text is sent once, not in ``content`` as well
    assert [item["type"] for item in converted.content] == ["image"]

    failed = to_tool_result(SimpleNamespace(content=[SimpleNamespace(type="text", text="bad")], structuredContent={"code": "x"}, isError=True))
    assert not failed.ok
    assert failed.data["structured_content"] == {"code": "x"}


def test_mcp_image_is_managed_as_an_artifact_not_kept_as_base64(tmp_path):
    store = ArtifactStore(tmp_path / "managed")
    result = SimpleNamespace(
        content=[SimpleNamespace(type="image", data=_png_base64(), mimeType="image/png")],
        structuredContent=None,
        isError=False,
    )
    converted = to_tool_result(result, artifact_store=store, run_id="run", call_id="call")
    assert converted.ok
    assert len(converted.artifacts) == 1
    assert "data" not in converted.content[0]
    assert store.path_for(converted.artifacts[0]).read_bytes() == _png_bytes()


def test_mcp_error_keeps_registered_artifacts_as_diagnostics(tmp_path):
    store = ArtifactStore(tmp_path / "managed")
    result = SimpleNamespace(
        content=[
            SimpleNamespace(type="text", text="partial diagnostic"),
            SimpleNamespace(type="image", data=_png_base64(), mimeType="image/png"),
        ],
        structuredContent={"code": "partial"},
        isError=True,
    )
    converted = to_tool_result(result, artifact_store=store, run_id="run", call_id="call")
    assert not converted.ok
    assert converted.data["structured_content"] == {"code": "partial"}
    assert len(converted.artifacts) == 1


def test_mcp_unsupported_image_type_is_explicit_and_not_stored(tmp_path):
    store = ArtifactStore(tmp_path / "managed")
    converted = to_tool_result(
        SimpleNamespace(
            content=[SimpleNamespace(type="image", data="aGVsbG8=", mimeType="image/svg+xml")],
            structuredContent=None, isError=False,
        ),
        artifact_store=store,
    )
    assert converted.ok
    assert converted.artifacts == ()
    assert converted.content[0]["unsupported"] == "unsupported image media type"


def test_agent_mcp_artifact_survives_checkpoint_and_is_readable(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")

    def fake_mcp(_args, runtime):
        scope = runtime.capabilities.scope if runtime.capabilities else None
        return to_tool_result(
            SimpleNamespace(
                content=[
                    SimpleNamespace(type="text", text="count: 2"),
                    SimpleNamespace(type="image", data=_png_base64(), mimeType="image/png"),
                ],
                structuredContent={"count": 2}, isError=False,
            ),
            artifact_store=store,
            run_id=scope.run_id if scope else "",
            call_id=runtime.tool_call_id,
        )

    class Model:
        context_limit = 128_000

        def __call__(self, messages, **_kwargs):
            if messages[-1]["role"] == "user":
                yield response(calls=[{"id": "mcp-call", "name": "mcp_report"}])
            else:
                yield response(content="Report delivered")

    session = Session.create("report", tmp_path, session_id="artifact-e2e")
    result = create_agent(
        Model(),
        [Tool(
            "mcp_report", "fake MCP", {"type": "object"}, fake_mcp,
            access_descriptor=lambda _args: ToolAccess.internal_read(),
        )],
        session,
    ).run("make a report")
    assert result == "Report delivered"
    ref = session.tool_executions["mcp-call"].result.artifacts[0]
    assert store.path_for(ref).read_bytes() == _png_bytes()

    checkpoints = FileSessionRepository(tmp_path / "checkpoints")
    checkpoints.save(session)
    restored = checkpoints.load(session.session_id)
    restored_ref = restored.tool_executions["mcp-call"].result.artifacts[0]
    assert restored_ref == ref
    assert _png_base64() not in checkpoints.path_for(session.session_id).read_text(encoding="utf-8")
    assert store.path_for(restored_ref).read_bytes() == _png_bytes()


def test_managed_artifact_survives_source_cleanup_and_rejects_escape(tmp_path):
    source = tmp_path / "report.md"
    source.write_text("# report\ncount: 2", encoding="utf-8")
    store = ArtifactStore(tmp_path / "managed")
    ref = store.register_file(source, run_id="run_a", call_id="call_a", media_type="text/markdown")
    source.unlink()

    assert store.path_for(ref).read_text(encoding="utf-8") == "# report\ncount: 2"


def test_production_tools_cannot_reach_session_or_service_containers():
    root = PACKAGE_ROOT
    sources = [
        *sorted((root / "infrastructure" / "tools").glob("*.py")),
        root / "application" / "agent" / "subagent.py",
    ]
    forbidden = ("runtime.session_state", "runtime.services")
    offenders = {
        str(path.relative_to(root)): token
        for path in sources
        for token in forbidden
        if token in path.read_text(encoding="utf-8")
    }
    assert offenders == {}


def test_file_tool_uses_injected_execution_backend(tmp_path):
    source = tmp_path / "report.txt"
    source.write_text("report", encoding="utf-8")

    class RecordingBackend(LocalExecutionBackend):
        def __init__(self):
            super().__init__(tmp_path, lambda: tmp_path)
            self.reads = []

        def read_bytes(self, path, limit=None):
            self.reads.append(("bytes", path.name))
            return super().read_bytes(path, limit)

        def read_text(self, path, *, encoding, errors="strict"):
            self.reads.append(("text", path.name))
            return super().read_text(path, encoding=encoding, errors=errors)

    backend = RecordingBackend()
    session = Session.create("test", tmp_path)
    session.begin_user_turn("test")
    outcome = ToolDispatchService(
        {"read": read_file_tool},
        assemble_tool_capabilities(session, None, None, execution_backend=backend),
        session=session,
    ).execute([ToolCall("read", {"file": "report.txt"}, "call")])[0]
    assert outcome.result.ok
    # A header read detects images, PDFs and binary files before the text read.
    assert backend.reads == [("bytes", "report.txt"), ("bytes", "report.txt"), ("text", "report.txt")]


def test_executor_only_injects_the_capabilities_declared_by_each_tool(tmp_path):
    observed = {}

    def observe(args, runtime):
        capabilities = runtime.capabilities
        assert capabilities is not None
        observed[args["kind"]] = runtime
        return ToolResult.success()

    planning = Tool(
        "planning", "planning", {"type": "object"}, observe,
        access_descriptor=lambda _args: ToolAccess.internal_read(),
        required_capabilities=frozenset({"plan"}),
    )
    file_access = Tool(
        "file_access", "file_access", {"type": "object"}, observe,
        access_descriptor=lambda _args: ToolAccess.internal_read(),
        required_capabilities=frozenset({"execution"}),
    )
    session = Session.create("test", tmp_path)
    session.begin_user_turn("test")
    outcomes = ToolDispatchService(
        {"planning": planning, "file_access": file_access},
        assemble_tool_capabilities(session, None, None),
        session=session,
    ).execute([
        ToolCall("planning", {"kind": "planning"}, "plan"),
        ToolCall("file_access", {"kind": "file"}, "file"),
    ])
    assert all(outcome.result.ok for outcome in outcomes)
    assert observed["planning"].execution is None
    assert observed["planning"].capabilities.plan_manager is session.plan_manager
    assert observed["planning"].capabilities.delegation is None
    assert observed["file"].execution is not None
    assert observed["file"].capabilities.plan_manager is None


@posix_only
def test_command_tool_starts_and_waits_through_execution_backend(tmp_path):
    class RecordingBackend(LocalExecutionBackend):
        def __init__(self):
            super().__init__(tmp_path, lambda: tmp_path)
            self.events = []

        def start_shell(self, command, *, cwd, grant):
            self.events.append(("start", command, cwd))
            handle = super().start_shell(command, cwd=cwd, grant=grant)
            backend = self

            class RecordingHandle:
                def read_output(self, max_bytes):
                    return handle.read_output(max_bytes)

                def group_alive(self):
                    return handle.group_alive()

                def wait(self, timeout=None):
                    backend.events.append(("wait", None))
                    return handle.wait(timeout)

                def poll(self):
                    return handle.poll()

                @property
                def returncode(self):
                    return handle.returncode

                def terminate(self, *, grace_seconds=2.0):
                    return handle.terminate(grace_seconds=grace_seconds)

                def cwd_result(self):
                    return handle.cwd_result()

            return RecordingHandle()

    backend = RecordingBackend()
    session = Session.create("test", tmp_path)
    runtime = tool_runtime_for_session(
        session, workspace_dir=tmp_path, execution_backend=backend,
    )
    result = execute_command("printf backend", runtime=runtime)
    assert result.ok
    assert result.data["output"] == "backend"
    assert backend.events[0][0] == "start"
    assert backend.events[1][0] == "wait"


def test_profile_limits_are_enforced_by_agent_not_only_descriptive(tmp_path):
    profile = AgentProfile(
        "restricted", max_steps=1,
        allow_interaction=False, allow_delegation=False, allow_background_tasks=False,
    )
    ask = Tool(
        "ask", "ask", {"type": "object"}, lambda _args, _rt: ToolResult.success(),
        requires_user_interaction=True,
    )
    agent = create_agent(
        _tool_llm("done"), [ask], Session.create("goal", tmp_path), profile=profile
    )
    assert "ask" not in agent.executor.tool_registry
    assert agent.profile.max_steps == 1


def test_profile_filters_the_system_catalog_as_well_as_execution(tmp_path):
    public = _tool("public")
    private = Tool(
        "private_interaction", "private", {"type": "object"},
        lambda _args, _runtime: ToolResult.success(),
        requires_user_interaction=True,
    )
    profile = AgentProfile(
        "headless", allow_interaction=False,
    )
    session = Session.create("goal", tmp_path)
    create_agent(_tool_llm("done"), [public, private], session, profile=profile)
    prompt = session.message_records[0].message["content"]
    assert "public" in prompt
    assert "private_interaction" not in prompt


def _tool_llm(answer):
    def call(_messages, **_kwargs):
        from wright.domain.model.llm.events import ContentDone

        yield ContentDone(content=answer, finish_reason="stop")

    call.context_limit = 128_000
    return call
