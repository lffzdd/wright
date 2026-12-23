import pytest

from tests.permission_helpers import permission_directories
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.approval import InteractiveApprovalHandler
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.infrastructure.tools.file import (
    edit_file_tool,
    read_file_tool,
    write_file_tool,
)
from wright.interfaces.rendering.silent import SilentRenderer

pytestmark = pytest.mark.usefixtures("asks_first")


class _MockRenderer(SilentRenderer):
    def __init__(self, *choices: str):
        super().__init__()
        self.choices = list(choices)
        self.prompts = []
        self.phases = []

    def on_tool_phase(self, tool_call, phase: str) -> None:
        self.phases.append((tool_call.id, phase))

    def prompt_permission(self, prompt):
        self.prompts.append(prompt)
        return self.choices.pop(0) if self.choices else "deny"


class _ChoicePrompter:
    def __init__(self, renderer: _MockRenderer) -> None:
        self._renderer = renderer

    def prompt_permission(self, prompt):
        return self._renderer.prompt_permission(prompt)

    def prompt_user(self, question: str, context: str = "", options: tuple[str, ...] = ()):
        del question, context, options
        return None


def _approval(renderer: _MockRenderer) -> InteractiveApprovalHandler:
    return InteractiveApprovalHandler(
        _ChoicePrompter(renderer),
        notify_phase=renderer.on_tool_phase,
    )


def _executor(session: Session, renderer: _MockRenderer) -> ToolDispatchService:
    resolver = AuthorizationWorkflow(approval_handler=_approval(renderer))
    return ToolDispatchService(
        {
            write_file_tool.name: write_file_tool,
            read_file_tool.name: read_file_tool,
            edit_file_tool.name: edit_file_tool,
        },
        assemble_tool_capabilities(
            session, None, None,
            workspace_dir=session.workspace_dir,
            cwd_provider=session.get_cwd,
        ),
        session=session,
        permission_workflow=resolver,
    )


def _run(executor: ToolDispatchService, call: ToolCall):
    return executor.execute([call])[0].result


def test_structured_prompt_uses_fixed_choice_ids(tmp_path):
    session = Session.create("permission", tmp_path)
    renderer = _MockRenderer("allow_once")
    result = _run(
        _executor(session, renderer),
        ToolCall("write", {"file": "a.txt", "content": "hello"}, "c1"),
    )
    assert result.ok
    ids = {choice.id for choice in renderer.prompts[0].choices}
    assert {"allow_once", "allow_session_rule", "allow_project_rule", "allow_user_rule", "deny"} <= ids
    assert renderer.prompts[0].targets == (str((tmp_path / "a.txt").resolve()),)
    assert renderer.phases == [("c1", "awaiting_approval")]


def test_outside_directory_choices_update_session_only_after_allow(tmp_path):
    workspace = tmp_path / "workspace"
    extra = tmp_path / "extra"
    workspace.mkdir()
    extra.mkdir()
    session = Session.create("outside grant", workspace)
    renderer = _MockRenderer("allow_session_directory_write")
    written = _run(
        _executor(session, renderer),
        ToolCall(
            "write",
            {"file": str(extra / "a.txt"), "content": "old line\n"},
            "c1",
        ),
    )
    assert written.ok
    assert permission_directories(session) == (extra.resolve(),)
    assert session.authorization.rules[0].kind == "directory"
    assert "allow_session_directory_write" in {choice.id for choice in renderer.prompts[0].choices}
    assert _run(
        _executor(session, _MockRenderer()),
        ToolCall("read", {"file": str(extra / "a.txt")}, "c2"),
    ).ok


def test_invalid_choice_is_fail_closed(tmp_path):
    session = Session.create("permission", tmp_path)
    result = _run(
        _executor(session, _MockRenderer("y")),
        ToolCall("write", {"file": "a.txt", "content": "hello"}, "c1"),
    )
    assert not result.ok


def test_approval_handler_cannot_persist_a_rule_or_change_tool_policy(tmp_path):
    session = Session.create("permission", tmp_path)
    renderer = _MockRenderer("allow_once")
    result = _run(
        _executor(session, renderer),
        ToolCall("write", {"file": "a.txt", "content": "hello"}, "c1"),
    )
    assert result.ok
    assert not hasattr(renderer, "on_remember")


def test_session_rule_choice_is_scoped_and_reused_by_the_same_resolver(tmp_path):
    session = Session.create("permission", tmp_path)
    renderer = _MockRenderer("allow_session_rule")
    executor = _executor(session, renderer)

    first = _run(
        executor,
        ToolCall(
            "write",
            {"file": "nested/a.txt", "content": "a"},
            "c1",
        ),
    )
    second = _run(
        executor,
        ToolCall(
            "write",
            {"file": "nested/b.txt", "content": "b"},
            "c2",
        ),
    )

    assert first.ok and not second.ok
    assert len(renderer.prompts) == 2
    assert not (tmp_path / "nested/b.txt").exists()


def test_persistent_rule_choice_is_returned_to_the_commit_adapter(tmp_path):
    session = Session.create("permission", tmp_path)
    renderer = _MockRenderer("allow_user_rule")
    resolver = AuthorizationWorkflow(approval_handler=_approval(renderer))
    executor = ToolDispatchService(
        {
            write_file_tool.name: write_file_tool,
            read_file_tool.name: read_file_tool,
            edit_file_tool.name: edit_file_tool,
        },
        assemble_tool_capabilities(
            session, None, None,
            workspace_dir=session.workspace_dir,
            cwd_provider=session.get_cwd,
        ),
        session=session,
        permission_workflow=resolver,
    )

    result = _run(
        executor,
        ToolCall(
            "write",
            {"file": "nested/a.txt", "content": "a"},
            "c1",
        ),
    )

    assert result.ok
    rule = executor.permissions.snapshot(session).settings.allow[0].to_persistent()
    assert rule["kind"] == "file"
    assert rule["tool_name"] == "*"
    assert rule["pattern"] == "nested/a.txt"
    assert rule["root"] == str(tmp_path.resolve())
    assert rule["operations"] == ["file_read", "file_write"]
    assert session.authorization.rules == ()


def test_cancelled_permission_is_denied(tmp_path):
    session = Session.create("permission", tmp_path)
    result = _run(
        _executor(session, _MockRenderer("deny")),
        ToolCall("edit", {"file": "a.txt", "old_text": "a", "new_text": "b"}, "c1"),
    )
    assert not result.ok


def test_empty_or_legacy_permission_answers_fail_closed(tmp_path):
    for choice in ("", "y", "a", "unknown"):
        session = Session.create("permission", tmp_path)
        result = _run(
            _executor(session, _MockRenderer(choice)),
            ToolCall("write", {"file": "a.txt", "content": "x"}, choice or "c1"),
        )
        assert not result.ok
