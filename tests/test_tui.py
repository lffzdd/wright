import io
import json
import queue
import sys
import threading
import time
from itertools import pairwise
from types import SimpleNamespace

import pytest
from rich.console import Console

from wright.application.session.directory import SessionDirectory
from wright.application.session.dispatch import (
    dispatch_slash,
    process_session_event,
    slash_command_matches,
)
from wright.application.session_runtime.interaction import RoutedPrompter
from wright.domain.model.session import SessionAuthorization
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.policy import PermissionChoice, PermissionPrompt
from wright.interfaces.cli.args import parse_cli_args
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.rendering.history import collect_history_pairs
from wright.interfaces.rendering.silent import SilentRenderer
from wright.interfaces.tui.app import WrightTUI, require_interactive_tty
from wright.interfaces.tui.blocks import (
    AssistantBlock,
    SubagentBlock,
    SystemBlock,
    ToolBlock,
)
from wright.interfaces.tui.composer import MultilineComposer
from wright.interfaces.tui.format import (
    _context_ring,
    _format_assistant_text,
    _tool_body,
    _tool_title,
    fitting_keys,
)
from wright.interfaces.tui.messages import SystemNotice
from wright.interfaces.tui.modals import PermissionModal
from wright.interfaces.tui.renderer import TUIRenderer
from wright.interfaces.tui.view_models import ToolView


def test_cli_ui_flag_defaults_to_web(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wright"])
    args = parse_cli_args()
    assert args.ui == "web"


def test_tui_exposes_a_visible_stop_binding():
    assert any(binding.key == "ctrl+x" and binding.action == "stop_turn" for binding in WrightTUI.BINDINGS)


def test_tui_keeps_application_host_alive_across_session_resume(tmp_path, monkeypatch):
    from wright.application.session.service import SessionService
    from wright.application.session_runtime.publisher import EventPublisher
    from wright.interfaces.interaction import InteractionHub

    class Host:
        def __init__(self):
            self.workspace_dir = tmp_path
            self.closed = 0
            self.state = "open"

        def close(self):
            self.closed += 1
            self.state = "closed"
            return True

        def has_active_work(self):
            return False

    host = Host()
    assembled_hosts = []

    class Saved:
        session_id = "saved"
        project_root = tmp_path.resolve()
        workspace_dir = tmp_path.resolve()
        environment = "worktree"
        base_commit = "abc"
        base_branch = "main"
        branch_name = "wright/saved"
        model_name = "test"
        user_goal = "kept"

        def current_goal(self):
            return self.user_goal

    def assemble(_config, *, session_id=None, application_host=None, interaction_broker=None, publisher=None, project_context=None, **_kwargs):
        assembled_hosts.append(application_host)
        chosen = application_host or host
        state = SimpleNamespace(
            session_id=session_id or "saved",
            authorization=SessionAuthorization(session_id or "saved"),
            lifecycle="open",
            model_name="test",
            execution_mode="sandbox",
            environment=getattr(project_context, "environment", "local"),
            workspace_dir=tmp_path,
            project_root=tmp_path,
            base_commit=getattr(project_context, "base_commit", ""),
            base_branch=getattr(project_context, "base_branch", None),
            branch_name=getattr(project_context, "branch_name", ""),
            user_goal="",
            work=None,
            message_records=[],
            turns=[],
            runs={},
            attachments={},
            documents={},
            current_run_status=lambda: "idle",
            active_run=lambda: None,
            attachment_records=lambda _ids: [],
            task_usage=lambda: SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            plan_manager=SimpleNamespace(has_plan=False, snapshot=lambda: {"steps": []}),
            request_context_tokens=0,
            context_tokens=0,
        )
        idle = threading.Event()
        idle.set()
        return SimpleNamespace(
            application_host=chosen,
            owns_application_host=True,
            session_state=state,
            agent=SimpleNamespace(checkpoint_store=None, on_run_started=None),
            publisher=publisher or EventPublisher(project_id="tui", session_id=state.session_id),
            interaction_broker=interaction_broker,
            event_queue=queue.Queue(),
            agent_idle=idle,
            cancellation_event=threading.Event(),
            autonomy_store=None,
            resumed=bool(getattr(_config, "resume", None)),
            project_context=project_context,
            permission_settings=SimpleNamespace(mode="default", additional_directories=[]),
        )

    monkeypatch.setattr(SessionService, "start", lambda self: None)
    monkeypatch.setattr(
        "wright.application.session.directory.shutdown_runtime",
        lambda _runtime: None,
    )
    monkeypatch.setattr(
        "wright.infrastructure.persistence.session.repository.FileSessionRepository.load",
        lambda _self, session_id: Saved(),
    )
    directory = SessionDirectory(tmp_path, assemble=assemble)
    first_hub = InteractionHub()
    second_hub = InteractionHub()
    first = directory.open(environment="local", interaction_broker=first_hub)
    resumed = directory.open(resume="saved", interaction_broker=second_hub)
    try:
        assert assembled_hosts == [None, host]
        assert first.runtime.application_host is resumed.runtime.application_host
        assert resumed.runtime.session_state.environment == "worktree"
        assert first.session_id in {
            item["session_id"] for item in directory.list_sessions() if item["active"]
        }
        assert resumed.session_id in {
            item["session_id"] for item in directory.list_sessions() if item["active"]
        }
        result: dict[str, object] = {}

        def ask() -> None:
            result["value"] = second_hub.request("permission", {"tool_name": "shell"})

        thread = threading.Thread(target=ask)
        thread.start()
        pending = None
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            pending = second_hub.poll()
            if pending is not None:
                break
            time.sleep(0.01)
        assert pending is not None
        assert first_hub.poll() is None
        assert second_hub.resolve(pending.request_id, "allow_once")
        thread.join(2)
        assert result["value"] == "allow_once"
    finally:
        directory.shutdown()
    assert host.closed == 1
    first_hub.close()
    assert first_hub.request("ask_user", {"question": "old"}) is None


def test_cli_ui_flag_accepts_tui(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wright", "--ui", "tui"])
    args = parse_cli_args()
    assert args.ui == "tui"


def test_cli_model_override(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wright", "--model", "test-model"])
    assert parse_cli_args().model == "test-model"


def test_cli_ui_flag_accepts_web(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wright", "--ui", "web"])
    args = parse_cli_args()
    assert args.ui == "web"
    assert args.web_port is None
    assert args.web_capacity == 4


def test_project_mcp_is_not_trusted_by_default(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wright"])
    assert parse_cli_args().trust_project_mcp is False

    monkeypatch.setattr(sys, "argv", ["wright", "--trust-project-mcp"])
    assert parse_cli_args().trust_project_mcp is True


def test_tui_requires_tty(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    with pytest.raises(SystemExit, match="TUI"):
        require_interactive_tty()


def test_terminal_selects_iterm_compatibility_driver():
    from wright.interfaces.tui.terminal import configure_terminal

    environment = {"TERM_PROGRAM": "iTerm.app"}
    configure_terminal(environment, "darwin")
    assert environment["TEXTUAL_DISABLE_KITTY_KEY"] == "1"
    assert environment["TEXTUAL_DRIVER"] == "wright.interfaces.tui.driver:ItermDriver"


def test_terminal_uses_default_driver_outside_iterm_and_keeps_user_override():
    from wright.interfaces.tui.terminal import configure_terminal

    default_environment: dict[str, str] = {}
    configure_terminal(default_environment, "darwin")
    assert "TEXTUAL_DISABLE_KITTY_KEY" not in default_environment
    assert "TEXTUAL_DRIVER" not in default_environment

    overridden_environment = {
        "LC_TERMINAL": "iTerm2",
        "TEXTUAL_DISABLE_KITTY_KEY": "0",
    }
    configure_terminal(overridden_environment, "darwin")
    assert overridden_environment["TEXTUAL_DISABLE_KITTY_KEY"] == "0"
    assert "TEXTUAL_DRIVER" not in overridden_environment


@pytest.mark.skipif(sys.platform == "win32", reason="iTerm driver requires POSIX termios")
def test_iterm_driver_uses_xterm_shift_enter_protocol(monkeypatch):
    import textual.constants
    from textual._xterm_parser import XTermParser

    from wright.interfaces.tui import driver

    assert driver._ENABLE_MODIFY_OTHER_KEYS == "\x1b[>4;1m"
    monkeypatch.setattr(textual.constants, "DISABLE_KITTY_KEY", True)
    parser = XTermParser()
    events = list(parser._sequence_to_key_events("\x1b[27;2;13~"))
    assert [event.key for event in events] == ["ctrl+j"]
    control_c = list(parser._sequence_to_key_events("\x03"))
    assert [event.key for event in control_c] == ["ctrl+c"]


def test_tui_renderer_streams_without_app():
    renderer = TUIRenderer()
    renderer.on_content_delta("hello ")
    renderer.on_content_delta("world")
    assert renderer.content == "hello world"
    renderer.on_final("hello world")
    assert renderer.final_answer == "hello world"


def test_tui_renderer_tracks_tools_without_app():
    renderer = TUIRenderer()
    call = ToolCall("ls", {"directory": "."}, "c1")
    renderer.on_tool_call(call)
    assert renderer.tools[0].name == "ls"
    assert renderer.tools[0].status == "planned"
    renderer.on_tool_phase(call, "awaiting_approval")
    assert renderer.tools[0].status == "awaiting_approval"
    renderer.on_tool_phase(call, "running")
    assert renderer.tools[0].status == "running"
    renderer.on_tool_result(call, ToolResult.success({"files": ["a.py"]}))
    assert renderer.tools[0].status == "done"
    assert renderer.tools[0].result == {"files": ["a.py"]}
    assert renderer.tools[0].display is None
    renderer.on_tool_result(
        ToolCall("write", {"file": "a.txt", "content": "secret"}, "c2"),
        ToolResult.success(
            {"message": "File written", "file": "a.txt", "chars": 6},
            display={"diff": "+hello\n", "additions": 1, "deletions": 0},
        ),
    )
    written = renderer.tools[1]
    assert written.display["diff"] == "+hello\n"
    assert written.result == {"message": "File written", "file": "a.txt", "chars": 6}


def test_tui_prompter_fail_closed_without_a_hub():
    prompter = RoutedPrompter(None)
    prompt = PermissionPrompt(
        "request", "write", "a.txt", "ask", (), targets=(),
        choices=(PermissionChoice("allow_once", "Allow once", "call", "none"),),
    )
    assert prompter.prompt_permission(prompt) == "deny"
    assert prompter.prompt_user("q") is None


def test_tui_prompter_uses_hub_off_collector_thread():
    hub = InteractionHub()
    prompter = RoutedPrompter(hub)
    answers: list[str] = []
    permission_prompt = PermissionPrompt(
        "request", "write", "file=a.txt", "ask", (), targets=(),
        choices=(PermissionChoice("allow_once", "Allow once", "call", "none"),
                 PermissionChoice("deny", "Deny", "none", "none")),
    )

    def agent() -> None:
        answers.append(prompter.prompt_permission(permission_prompt))

    import threading
    import time

    thread = threading.Thread(target=agent)
    thread.start()
    deadline = time.time() + 10
    while not hub.has_pending() and time.time() < deadline:
        time.sleep(0.01)
    request = hub.poll()
    assert request is not None
    assert request.kind == "permission"
    assert hub.resolve(request.request_id, "allow_once") is True
    thread.join(timeout=2)
    assert answers == ["allow_once"]


def test_tui_renderer_completion_rejected_is_a_notice():
    renderer = TUIRenderer()
    renderer.on_content_delta("draft")
    renderer.on_completion_rejected([type("Issue", (), {"message": "计划未完成"})()])
    assert renderer.content == ""
    assert any("Completion check failed" in item for item in renderer.notices)
    assert any("计划未完成" in item for item in renderer.notices)


def test_tui_usage_separates_task_and_context():
    renderer = TUIRenderer()
    renderer.on_usage(12_000, 800, 12_800, 128_000)
    sent = []
    renderer._emit = sent.append
    renderer.on_usage_summary(20_000, 2_000, 22_000)
    assert sent[-1].detail == "This turn:\n20,000 tokens in\n2,000 tokens out\n22,000 tokens in total"
    assert (renderer.context_tokens, renderer.context_limit) == (12_000, 128_000)


def test_context_ring_uses_current_session_context():
    assert _context_ring(None, 128_000) == (
        "○", "Waiting for context", "Context window:\nWaiting for a context limit",
    )
    assert _context_ring(64_000, 128_000) == (
        "◑ 64K / 128K",
        "Context window:\n50% full\n64,000 of 128,000 tokens",
        "normal",
    )


def test_tui_attach_flag_tracks_lifecycle():
    renderer = TUIRenderer()
    assert not TUIRenderer.is_active()
    renderer.attach(object())
    try:
        assert TUIRenderer.is_active()
    finally:
        renderer.detach()
    assert not TUIRenderer.is_active()


def test_history_slash_on_non_console_renderer():
    from wright.application.session_runtime.publisher import EventPublisher
    from wright.interfaces.rendering.subscriber import RendererEventSubscriber

    class Capture(SilentRenderer):
        def __init__(self) -> None:
            self.notices: list[str] = []

        def on_system_notice(self, text: str, *, code: str = "", params: dict | None = None) -> None:
            self.notices.append(text)

    renderer = Capture()
    publisher = EventPublisher(project_id="project", session_id="session")
    publisher.add_listener(RendererEventSubscriber(renderer))
    rt = SimpleNamespace(event_renderer=renderer, publisher=publisher, session_state=None)
    assert dispatch_slash("/history", rt) is True
    assert renderer.notices
    assert "The conversation is above" in renderer.notices[0]


def test_slash_command_matches_and_completion_selection():
    from wright.interfaces.tui.slash import SlashCompletion, tui_help_text

    assert [command.name for command in slash_command_matches("/hi")] == ["/history"]
    completion = SlashCompletion()
    completion.update("/")
    assert completion.selected is not None
    assert "/clear" in [command.name for command in completion.matches]
    completion.move(1)
    assert completion.selected is not None
    completion.update("/history ")
    assert completion.matches == ()
    assert "/model" in tui_help_text()


def test_skills_in_use_complete_as_slash_commands():
    from wright.interfaces.tui.slash import SlashCompletion

    skills = [
        {"id": "review", "description": "Review changes", "enabled": True},
        {"id": "rewrite", "description": "Turned off", "enabled": False},
        {"id": "resume", "description": "Hidden by the command", "enabled": True},
    ]
    completion = SlashCompletion()
    completion.update("/re", skills)
    assert [command.name for command in completion.matches] == ["/resume", "/rewind", "/ref", "/rename", "/review"]
    assert completion.matches[0].description != "Hidden by the command"


def test_the_selected_slash_command_stays_in_the_visible_rows():
    from wright.interfaces.tui.slash import MENU_ROWS, SlashCompletion

    completion = SlashCompletion()
    completion.update("/")
    for _ in completion.matches:
        rows = completion.window()
        assert len(rows) == MENU_ROWS
        assert [command for selected, command in rows if selected] == [completion.selected]
        completion.move(1)


def test_session_control_preserves_model_choices():
    from wright.interfaces.tui.session_control import available_models

    assert available_models("current", "fast,current,fast, careful ") == (
        "fast", "current", "careful",
    )


def test_process_model_name_uses_cli_then_configured_model():
    from wright.interfaces.tui.session_control import process_model_name

    assert process_model_name(None) == ""
    assert process_model_name("  ") == ""
    assert process_model_name(None, "  env-model  ") == "env-model"
    assert process_model_name(" cli-model ", "env-model") == "cli-model"


def test_tui_model_switch_updates_the_active_llm_client():
    import threading

    from wright.interfaces.tui.app import WrightTUI

    class ModelTestApp(WrightTUI):
        def _refresh_status(self) -> None:
            pass

    renderer = TUIRenderer()
    llm = SimpleNamespace(model="first")
    idle = threading.Event()
    idle.set()
    rt = SimpleNamespace(
        renderer=renderer,
        llm=llm,
        agent=SimpleNamespace(llm=llm, checkpoint_store=None),
        agent_idle=idle,
        session_state=SimpleNamespace(model_name="first"),
    )
    app = ModelTestApp(rt)
    app._set_model("second")
    assert llm.model == "second"
    assert rt.session_state.model_name == "second"
    assert "first  →  second" in renderer.notices[-1]


@pytest.mark.anyio
async def test_tui_slash_menu_navigates_and_completes():
    from wright.interfaces.tui.app import WrightTUI

    class SlashTestApp(WrightTUI):
        def _seed_history(self) -> None:
            pass

        def _refresh_status(self) -> None:
            pass

        def _session_loop(self) -> None:
            pass

    rt = SimpleNamespace(
        renderer=TUIRenderer(),
        event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    )
    app = SlashTestApp(rt)
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        composer.load_text("/")
        await pilot.pause()
        suggestions = app.query_one("#slash-suggestions")
        assert suggestions.display is True
        await pilot.press("down", "tab")
        assert composer.text == "/status "
        assert suggestions.display is False


def test_help_and_status_slash_commands_render_notices():
    class Capture(SilentRenderer):
        def __init__(self) -> None:
            self.notices: list[str] = []

        def on_system_notice(self, text: str, *, code: str = "", params: dict | None = None) -> None:
            self.notices.append(text)

    usage = SimpleNamespace(prompt_tokens=12, completion_tokens=3, total_tokens=15)
    session = SimpleNamespace(
        session_id="abc123",
        status="idle",
        workspace_dir="/tmp/project",
        task_usage=lambda: usage,
    )
    renderer = Capture()
    rt = SimpleNamespace(renderer=renderer, event_renderer=renderer, session_state=session)
    assert dispatch_slash("/help", rt) is True
    assert "/history" in renderer.notices[-1]
    assert dispatch_slash("/status", rt) is True
    assert "abc123" in renderer.notices[-1]


def test_process_session_event_exit_stops():
    assert process_session_event(SimpleNamespace(), "EXIT", None) is True


def test_collect_history_pairs_empty():
    session = SimpleNamespace(turns=[], message_records=[])
    assert collect_history_pairs(session) == []


def test_tool_title_formats_icons_and_arguments():
    running = ToolView(key="1", name="shell", arguments={"command": "pytest -v"}, status="running")
    assert _tool_title(running).plain == "◆ Run pytest -v"

    done = ToolView(key="2", name="edit", arguments={"file": "src/app.py", "old_text": "a", "new_text": "b"}, status="done")
    assert _tool_title(done).plain == "◆ Edit src/app.py"

    err = ToolView(key="3", name="web_search", arguments={"query": "python"}, status="error")
    assert _tool_title(err).plain == '✗ Search the web "python"'


def test_tool_body_renders_edit_file_replacement():
    from rich.console import Group

    tool = ToolView(
        key="1",
        name="edit",
        arguments={"file": "app.py", "old_text": "line1", "new_text": "line2"},
        status="done",
        result={"message": "File updated"},
    )
    body = _tool_body(tool)
    assert isinstance(body, Group)
    rendered_text = "".join(str(r) for r in body.renderables)
    assert "line1" in rendered_text
    assert "line2" in rendered_text


def test_tool_body_prefers_display_diff_over_arguments_and_result():
    tool = ToolView(
        key="1",
        name="write",
        arguments={"file": "app.py", "content": "secret payload"},
        status="done",
        result={"message": "File written", "file": "app.py", "chars": 14},
        display={"diff": "--- a/app.py\n+++ b/app.py\n@@ -0,0 +1 @@\n+visible\n", "additions": 1, "deletions": 0},
    )
    rendered_text = str(_tool_body(tool))
    assert "visible" in rendered_text
    assert "secret payload" not in rendered_text
    assert "File written" not in rendered_text


def test_assistant_block_markdown_and_draft():
    from rich.markdown import Markdown as RichMarkdown

    assert _format_assistant_text("streaming text", draft=True) == "streaming text"
    rendered = _format_assistant_text("# Title\n```python\nprint(1)\n```", draft=False)
    assert isinstance(rendered, RichMarkdown)


@pytest.mark.anyio
async def test_assistant_block_mount_and_render():
    from textual.app import App, ComposeResult

    class DummyApp(App):
        def compose(self) -> ComposeResult:
            yield AssistantBlock("draft...", draft=True)
            yield AssistantBlock("# Final answer\n```python\nprint('ok')\n```", draft=False)

    app = DummyApp()
    async with app.run_test() as pilot:
        await pilot.pause()


@pytest.mark.anyio
async def test_multiline_composer_submits_on_enter_and_accepts_newline_shortcuts():
    from textual.app import App, ComposeResult

    class DummyApp(App):
        def __init__(self) -> None:
            super().__init__()
            self.submitted: list[str] = []

        def compose(self) -> ComposeResult:
            yield MultilineComposer(id="composer")

        def on_multiline_composer_submitted(
            self, event: MultilineComposer.Submitted,
        ) -> None:
            self.submitted.append(event.value)

    app = DummyApp()
    async with app.run_test() as pilot:
        composer = app.query_one(MultilineComposer)
        composer.focus()
        await pilot.press(
            "h", "i", "shift+enter", "t", "h", "e", "r", "e",
            "ctrl+j", "l", "i", "n", "e", "3",
            "shift+enter", "l", "i", "n", "e", "4",
        )
        assert composer.text == "hi\nthere\nline3\nline4"
        assert composer.styles.height.value == 4
        await pilot.press("enter")
        assert app.submitted == ["hi\nthere\nline3\nline4"]
        assert composer.text == ""
        assert composer.styles.height.value == 1


@pytest.mark.anyio
async def test_permission_modal_shows_scope_preview_and_escape_denies():
    from textual.app import App
    from textual.widgets import Button, Static

    from wright.interfaces.tui.modals import PermissionModal

    class Host(App):
        def __init__(self) -> None:
            super().__init__()
            self.result: str | None = None

        def on_mount(self) -> None:
            def done(choice: str | None) -> None:
                self.result = choice

            self.push_screen(
                PermissionModal(
                    tool_name="write",
                    subject="nested/a.txt",
                    risk_flags=("writes_files",),
                    reason="needs approval <script>",
                    grant_summary="Adds file root " + ("nested/" * 40),
                    preview="new line <b>literal</b>",
                    choices=(
                        {
                            "id": "allow_once",
                            "label": "Allow once",
                            "scope": "This invocation only",
                            "persistence": "No save",
                        },
                        {
                            "id": "deny",
                            "label": "Deny",
                            "scope": "No execution",
                            "persistence": "No save",
                        },
                    ),
                ),
                done,
            )

    app = Host()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        rendered = " ".join(
            str(widget.render())
            for widget in (*app.screen.query(Static), *app.screen.query(Button))
        )
        assert "needs approval <script>" in rendered
        assert "Adds file root" in rendered
        assert "new line <b>literal</b>" in rendered
        assert "This invocation only" in rendered
        await pilot.press("escape")
        await pilot.pause()
        assert app.result == "deny"


class ScrollTestApp(WrightTUI):
    """Only the transcript, without a session behind it."""

    def _seed_history(self) -> None:
        pass

    def _refresh_status(self) -> None:
        pass

    def _session_loop(self) -> None:
        pass


@pytest.mark.anyio
async def test_tui_transcript_keeps_reader_position_until_asked_to_follow():
    rt = SimpleNamespace(
        renderer=TUIRenderer(),
        event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    )
    app = ScrollTestApp(rt)
    async with app.run_test(size=(80, 24)) as pilot:
        transcript = app._transcript()
        for index in range(80):
            transcript.mount(SystemBlock(f"line {index}"))
        await pilot.pause()
        app.action_scroll_end()
        await pilot.pause()
        assert transcript.scroll_y == transcript.max_scroll_y > 0

        transcript.scroll_home(animate=False)
        await pilot.pause()
        app.on_system_notice(SystemNotice("new event"))
        await pilot.pause()
        assert transcript.scroll_y == 0

        app.action_scroll_end()
        await pilot.pause()
        assert transcript.scroll_y == transcript.max_scroll_y


@pytest.mark.anyio
async def test_closed_tool_cards_follow_each_other_and_other_blocks_keep_an_empty_line():
    app = ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))
    read = [ToolBlock(ToolView(str(n), "read", {"file": "a.py"}, "done")) for n in range(4)]
    blocks = [AssistantBlock("before"), *read, AssistantBlock("after")]
    async with app.run_test(size=(80, 40)) as pilot:
        await app.query_one("#transcript").mount(*blocks)
        read[2].collapsed = False
        await pilot.pause()
        gaps = [below.region.y - above.region.bottom for above, below in pairwise(blocks)]
    assert gaps == [1, 0, 1, 1, 1]


@pytest.mark.anyio
async def test_the_key_for_tool_details_works_while_the_message_box_has_the_focus():
    app = ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))
    agent = SubagentBlock({"task_id": "t", "title": "look", "task": "look around", "status": "completed"})
    cards = [ToolBlock(ToolView("1", "read", {"file": "a.py"}, "done")), agent]
    replaced = ToolBlock(ToolView("2", "spawn_agent", {}, "done"))
    async with app.run_test(size=(80, 40)) as pilot:
        await app.query_one("#transcript").mount(*cards, replaced)
        replaced.display = False
        app.query_one(MultilineComposer).focus()
        await pilot.press("ctrl+o")
        assert [card.collapsed for card in cards] == [False, False]
        await pilot.press("ctrl+o")
        assert [card.collapsed for card in cards] == [True, True]


def test_the_line_of_keys_drops_whole_keys_and_keeps_the_way_to_the_others():
    line = "Enter:send  │  Esc:stop  │  /:commands  │  /help:keys"
    assert fitting_keys(line, 80) == line
    assert fitting_keys(line, 40) == "Enter:send  │  Esc:stop  │  /help:keys"
    assert fitting_keys(line, 5) == "/help:keys"


@pytest.mark.anyio
async def test_a_tall_dialog_does_not_make_the_window_scroll():
    app = ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))
    async with app.run_test(size=(60, 24)) as pilot:
        app.push_screen(PermissionModal("shell", preview="\n".join(map(str, range(40))), choices=[{"id": "allow_once"}, {"id": "deny"}]))
        await pilot.pause()
        assert not app.screen_stack[0].show_vertical_scrollbar


@pytest.mark.anyio
async def test_a_title_without_room_ends_in_an_ellipsis():
    app = ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))
    card = ToolBlock(ToolView("1", "read", {"file": "a.py"}, "error", error="它说明了很长的原因" * 20))
    async with app.run_test(size=(80, 40)) as pilot:
        await app.query_one("#transcript").mount(card)
        await pilot.pause()
        title = card.query_one("CollapsibleTitle")
        assert title.region.right <= card.region.right
        assert "…" in "".join(segment.text for segment in title.render_line(0))


@pytest.mark.anyio
async def test_every_suggested_file_can_be_seen_when_it_is_chosen():
    app = ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))
    async with app.run_test(size=(80, 40)) as pilot:
        app._mentions = [{"path": f"src/file{n}.py"} for n in range(8)]
        for index in range(8):
            app._mention_index = index
            app._render_mention_suggestions()
            await pilot.pause()
            menu = app.query_one("#slash-suggestions")
            rows = str(menu.render()).splitlines()
            assert f"❯ src/file{index}.py" in rows[: menu.content_size.height]
            assert menu.content_size.height == len(rows)


@pytest.mark.anyio
async def test_only_the_latest_retry_of_a_request_is_shown():
    app = ScrollTestApp(SimpleNamespace(
        renderer=TUIRenderer(), event_queue=SimpleNamespace(put_nowait=lambda _event: None),
    ))
    async with app.run_test(size=(80, 24)) as pilot:
        for text in ("again in 1 s", "again in 2 s"):
            app.on_system_notice(SystemNotice(text, "notice.model_retry"))
        app.on_system_notice(SystemNotice("something else"))
        app.on_system_notice(SystemNotice("again in 1 s, next request", "notice.model_retry"))
        await pilot.pause()
        shown = [str(block.render()) for block in app.query(SystemBlock)]
    assert shown == ["again in 2 s", "something else", "again in 1 s, next request"]


def test_finished_background_task_does_not_wake_a_failed_turn(tmp_path):
    from wright.application.session_runtime.publisher import EventPublisher
    from wright.domain.model.session import Session

    session = Session.create("root", tmp_path)
    session.begin_user_turn("go")
    run_id = session.active_run_id
    session.mark_failed(error="APIError: usage limit")
    woken, notices = [], []
    notice = {"task": {"run_id": run_id, "command_id": "cmd_1", "status": "completed"}}
    rt = SimpleNamespace(
        session_state=session,
        services=SimpleNamespace(loop_registry=None, job_scheduler=None, agent_background=None),
        agent_idle=threading.Event(),
        runtime_resources=SimpleNamespace(commands=SimpleNamespace(notice=lambda _id: notice)),
        agent=SimpleNamespace(run_runtime_event=woken.append),
        publisher=EventPublisher(project_id="project", session_id=session.session_id),
        cancellation_event=threading.Event(),
        event_renderer=SimpleNamespace(on_system_notice=lambda text, **_kw: notices.append(text)),
    )

    process_session_event(rt, "TASK_DONE", "cmd_1")

    # Waking it would only repeat the failed request (a usage limit, a bad key).
    assert woken == []
    assert notices and "cmd_1" in notices[0]
    session.begin_user_turn("again")
    notice["task"]["run_id"] = session.active_run_id
    process_session_event(rt, "TASK_DONE", "cmd_1")
    assert woken == [notice]


@pytest.mark.parametrize("key", ["command_id", "agent_task_id"])
def test_a_result_the_agent_already_read_does_not_wake_it(tmp_path, key):
    from wright.application.session_runtime.publisher import EventPublisher
    from wright.domain.model.session import Session

    session = Session.create("root", tmp_path)
    session.begin_user_turn("go")
    woken = []
    notice = {"task": {"run_id": session.active_run_id, key: "job_1", "status": "completed"}}
    rt = SimpleNamespace(
        session_state=session,
        services=SimpleNamespace(loop_registry=None, job_scheduler=None, agent_background=None),
        agent_idle=threading.Event(),
        runtime_resources=SimpleNamespace(commands=SimpleNamespace(notice=lambda _id: notice)),
        agent=SimpleNamespace(run_runtime_event=woken.append),
        publisher=EventPublisher(project_id="project", session_id=session.session_id),
        cancellation_event=threading.Event(),
        event_renderer=SimpleNamespace(on_system_notice=lambda *_a, **_kw: None),
    )

    def read(identifier, terminal):
        session.append_message({"role": "tool", "tool_call_id": "call_1", "content": json.dumps(
            {"ok": True, "err": "", "data": {key: identifier, "terminal": terminal}})}, source="tool_result")

    read("job_1", False)
    read("job_2", True)
    process_session_event(rt, "TASK_DONE", "job_1")
    assert woken == [notice]

    read("job_1", True)
    process_session_event(rt, "TASK_DONE", "job_1")
    assert woken == [notice]
    assert rt.agent_idle.is_set()


def test_a_shell_result_shows_its_output_and_the_persons_own_command_is_open():
    from wright.interfaces.tui.format import _tool_body
    def text(tool):
        console = Console(width=100, file=io.StringIO())
        console.print(_tool_body(tool))
        return console.file.getvalue()

    data = {"output": "line one", "returncode": 0, "cwd": "."}
    restored = ToolView(key="call_1", name="shell", arguments={"command": "ls"}, status="done", result=data)
    assert "line one" in text(restored) and "returncode" not in text(restored)
    failed = ToolView(
        key="own_1", name="shell", arguments={"command": "ls"}, status="error", error="Command exited with code 2",
        failure={"ok": False, "err": "Command exited with code 2", "data": {**data, "returncode": 2}},
    )
    assert "line one" in text(failed) and "code 2" in text(failed)
    assert ToolBlock(restored).collapsed and not ToolBlock(failed).collapsed
