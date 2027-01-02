"""Textual fullscreen host. Owns the event loop; Agent runs on a worker thread."""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from functools import wraps
from pathlib import Path
from typing import Any, ClassVar
from uuid import uuid4

from rich.text import Text
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.content import Content
from textual.events import Key
from textual.markup import escape
from textual.timer import Timer
from textual.widgets import Static

from ...application.composition.model_sdk import preload_model_sdk
from ...application.composition.runtime import WrightRuntime, assemble_runtime
from ...application.composition.settings import load_settings
from ...application.composition.terminal_input import (
    copy_text,
    edit_text,
    prompt_history,
)
from ...application.composition.updates import newer_version
from ...application.session.controls import (
    ControlAction,
    apply_control,
    cycle_mode,
    interpret_control,
    rewind_to,
    unknown_command,
)
from ...application.session.dispatch import SlashCommand
from ...application.session.service import (
    SessionService,
    SessionServiceError,
    plan_brief,
    plan_steps,
    set_session_model,
)
from ...application.session.title import is_unlabeled
from ...application.workspace.context_usage import context_used
from ...application.workspace.references import active_mention_query, shown_words
from ...core.git import head_branch
from ...core.logger import drawn_terminal, get_logger
from ...core.true_paths import resolved
from ...domain.gateway.prompt_history import PromptHistory
from ...domain.gateway.runtime_types import EditorUnavailable
from ...domain.model.mcp import MCP_TOOL_PREFIX
from ...domain.model.work import DEFAULT_WORK
from ..background.goodbye import end_interface
from ..background.home import TerminalHome
from ..cli.first_model import connect_provider_beside_a_loop, open_with_model
from ..cli.resume_select import choose_resume_session
from ..cli.startup import (
    joined_text,
    open_error_text,
    session_saved_text,
    still_running_elsewhere,
)
from ..command_names import mcp_prompt_commands
from ..commands import control_text, mode_name, other_sessions, waiting_text
from ..dictation import Dictation
from ..first_message import FirstMessage, first_message
from ..i18n import effort_options, error_text, language_label, queue_text, set_locale, t
from ..interaction import InteractionHub, InteractionRequest
from ..rendering.activity import plan_progress, usage_line, wake_text
from ..rendering.attach import attach_renderer, detach_renderer, rejoin_renderer
from ..rendering.contracts import own_command_id
from ..rendering.goal import goal_state
from ..rendering.history import show_joined_history
from ..rendering.notify import TurnNotifier
from ..rendering.offers import meant, worded
from ..rendering.wrapping import wrap_rich_text, wrap_textual_input
from ..session_operations import session_operations
from ..take_out import take_out
from ..typed_input import send_typed
from .activity import Activity
from .blocks import (
    AssistantBlock,
    ReasoningBlock,
    SubagentBlock,
    SystemBlock,
    TaskUsageBlock,
    ToolBlock,
    UserBlock,
)
from .composer import MultilineComposer
from .format import (
    _context_ring,
    _json_text,
    fitting_keys,
    in_plan_pane,
    key_line,
    task_usage_detail,
)
from .history_search import HistorySearchModal
from .messages import (
    AgentEventNotice,
    DraftFreeze,
    FinalAnswer,
    InteractionNeeded,
    SessionChanged,
    StatusChanged,
    StreamRefresh,
    SystemNotice,
    TaskUsage,
    TerminalWrite,
    ToolUpsert,
    TurnBegin,
    UserMessage,
)
from .modals import (
    PERMISSION_FIELDS,
    AskUserModal,
    ModelModal,
    PermissionModal,
    PickModal,
    ResumeModal,
    RewindFilesModal,
    RewindModal,
)
from .palette import PaletteItem, PaletteModal, palette_items
from .plan import PlanPane
from .renderer import TUIRenderer
from .session_control import available_models
from .slash import (
    SlashCompletion,
    menu_window,
    needs_argument,
    tui_help_text,
    tui_slash_commands,
)
from .styles import ANSI_COLORS, APP_CSS, GRAY
from .transcript import Asked, GroupRow, Transcript
from .view_models import ToolView
from .viewer import EntryViewer
from .welcome import Welcome, WelcomeRow

logger = get_logger(__name__)

_QUIT_SECONDS = 2.0
_ESCAPE_SECONDS = 1.5
_MODE_HINT_SECONDS = 5.0
_VOICE_SECONDS = 12.0
_PATH_LENGTH = 48
_RETRY_NOTICE = "notice.model_retry"
# Commands that offer a list when no value is given, and where the current one is.
_PICKED = {"permission": "permission_mode", "mode": "interaction_mode", "effort": "reasoning_effort", "work": ""}


def _of_shown_session(handler: Callable[[Any, Any], None]) -> Callable[[Any, Any], None]:
    """Skip what another session's renderer drew before this one was shown, and what comes while the app closes."""

    @wraps(handler)
    def handle(self: Any, event: Any) -> None:
        if not event.outdated and self.query("#transcript"):
            handler(self, event)

    return handle


def require_interactive_tty() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit(t("cli.tui_tty_required"))


class WrightTUI(App):
    """Fullscreen Wright session. Input stays pinned; Agent runs off-thread."""

    TITLE = "wright"
    ENABLE_COMMAND_PALETTE = False
    CSS = APP_CSS
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+c", "interrupt", "Interrupt", show=False),
        Binding("ctrl+x", "stop_turn", "Stop", priority=True),
        Binding("ctrl+shift+x", "stop_all", "Stop all", priority=True),
        Binding("ctrl+o", "toggle_tools", "Toggle tools", show=False),
        Binding("ctrl+t", "toggle_plan", "Plan", show=False),
        Binding("ctrl+g", "edit_message", "Edit in your editor", show=False),
        Binding("ctrl+r", "search_history", "Search messages", show=False),
        # The first is what most terminals send for it.
        Binding("ctrl+@,ctrl+space", "dictate", "Dictate", show=False),
        Binding("ctrl+p", "palette", "Commands", show=False),
        Binding("ctrl+l", "scroll_end", "Scroll to bottom", show=False),
    ]

    def __init__(
        self,
        rt: WrightRuntime,
        *,
        renderer: TUIRenderer | None = None,
        service: SessionService | None = None,
        directory: Any = None,
        listener_id: str | None = None,
        joined: Any = None,
        first: FirstMessage | None = None,
        can_leave: bool = False,
    ) -> None:
        """``joined`` is the open session when another process runs it. ``first`` is sent at once.

        ``can_leave`` says whether this process can go on without the terminal.
        """
        super().__init__()
        self.ansi_theme_dark = ANSI_COLORS
        wrap_rich_text()
        wrap_textual_input()
        self._first = first
        self._can_leave = can_leave
        # The person left and wants the work here to go on.
        self.leaves_work = False
        self.rt = rt
        self.directory = directory
        self._listener_id = listener_id
        self._joined = joined
        # Sending to another process may wait, for example while the session moves here.
        self._sending = asyncio.Lock()
        selected = renderer if renderer is not None else getattr(rt, "renderer", None)
        if not isinstance(selected, TUIRenderer):
            raise TypeError("TUI host requires TUIRenderer")
        self.renderer = selected
        if service is not None:
            self.service: SessionService | None = service
        else:
            self.service = SessionService(rt) if hasattr(rt, "publisher") else None
        self.session_thread: Any | None = None
        self._draft: AssistantBlock | None = None
        self._reasoning: ReasoningBlock | None = None
        self._tools: dict[str, ToolBlock] = {}
        self._agents: dict[str, SubagentBlock] = {}
        self._draining = False
        self._active_request: InteractionRequest | None = None
        self._slash_completion = SlashCompletion()
        self._completed_text = ""  # what the menu was made for
        self._mentions: list[dict[str, Any]] = []
        self._mention_index = 0
        self._documents: list[str] = []
        # Documents added to sessions that are open but not shown, by session id.
        self._other_documents: dict[str, list[str]] = {}
        self._quit_until = 0.0
        self._escape_until = 0.0
        # What Shift+Tab chose, shown for a moment instead of the keys.
        self._mode_hint: Text | None = None
        self._mode_hint_timer: Timer | None = None
        self._voice_line: str | None = None  # shown instead of the keys while somebody talks
        self._dictation = Dictation(
            self._place, show=self._show_voice, insert=self._write_spoken,
            problem=lambda text: self.notify(text, severity="warning", markup=False, timeout=_VOICE_SECONDS),
        )
        # Whether the terminal has the focus. None until it reports a change; some never do.
        self._in_view: bool | None = None

    def notify_with(self, method: str) -> None:
        """Call for the person when a turn ends or waits for them while they look elsewhere."""
        self.renderer.notifier = TurnNotifier(
            lambda sequence: self.post_message(TerminalWrite(sequence)), method, in_view=lambda: self._in_view,
        )

    def on_terminal_write(self, event: TerminalWrite) -> None:
        if self._driver is not None:
            self._driver.write(event.sequence)
            self._driver.flush()

    def on_app_focus(self) -> None:
        self._in_view = True

    def on_app_blur(self) -> None:
        self._in_view = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="status"):
            yield Static("", id="branch", markup=False)
            yield Static("", id="workspace", markup=False)
            yield Static("", id="status-meta", markup=False)
            yield Static("○", id="context")
        with Container(id="conversation"):
            yield Transcript(id="transcript")
            yield Asked()
        with Vertical(id="composer-wrap"):
            yield PlanPane()
            yield Activity()
            yield Static("", id="attachments", markup=False)
            yield Static("", id="slash-suggestions", markup=False)
            with Horizontal(id="composer-box"):
                yield Static("❯", id="prompt-mark", markup=False)
                yield MultilineComposer(
                    placeholder=t("tui.placeholder_idle"),
                    id="composer",
                )
            yield Static("", id="composer-hint", markup=False)

    def on_mount(self) -> None:
        self.renderer.attach(self)
        self.query_one("#composer", MultilineComposer).takes_enter = self._end_dictation
        hub = getattr(self.rt, "interaction_broker", None)
        if hub is not None and hasattr(hub, "bind_collector"):
            hub.bind_collector(interrupt=self._interrupt_for_interaction)
        if self._joined is not None:
            self._show(self._joined)
        else:
            self._seed_history()
        self._follow_output()
        self._refresh_status()
        self.set_interval(0.25, self._refresh_status)
        if self.service is not None:
            self.service.start()
            self.session_thread = self.service.runner.thread
        composer = self.query_one("#composer", MultilineComposer)
        composer.focus()
        if self._first is not None:
            self._send_first(self._first, composer)

    def _send_first(self, first: FirstMessage, composer: MultilineComposer) -> None:
        """The task Wright was started with, as if it had been typed."""
        try:
            self._documents.extend(first.store_documents(self.service))
        except SessionServiceError as exc:
            self.renderer.on_system_notice(error_text(exc))
            composer.set_text(first.text)
            return
        text = " ".join(part for part in (first.text, composer.images.add(list(first.images))) if part)
        composer.post_message(MultilineComposer.Submitted(text))

    def on_unmount(self) -> None:
        self._dictation.cancel()  # or the microphone would stay open
        self.renderer.detach()
        if self.directory is None and self.service is not None:
            self.service.close(wait_timeout=0)

    def _seed_history(self, view: dict[str, Any] | None = None) -> None:
        """Draw what is on record. ``view`` also has the turn in progress and the queue."""
        transcript = self._transcript()
        if self.rt.resumed:
            sid = self.rt.session_state.session_id
            transcript.mount(SystemBlock(t("history.resumed", session=sid)))
        session = self.rt.session_state
        records = session.message_records
        positions = {record.id: index for index, record in enumerate(records)}
        shown_turn: str | None = None
        restored = False
        if view is not None:
            history = view["history"]
        else:
            history = self.service.history() if self.service is not None else []
        active = view["active_turn"] if view is not None else None
        queued = view["queued"] if view is not None else []
        sent: dict[str, str] = {}
        for item in history:
            sent.setdefault(str(item.get("turn_id") or ""), str(item.get("user") or ""))
        waiting = [active, *queued] if active else queued
        here = [*sent.values(), *(text for item in waiting if (text := str(item.get("prompt") or "")))]
        past = self._prompt_history()
        # The messages of this session come first; behind them, those of the project's other sessions.
        others = [prompt.text for prompt in past.entries() if prompt.text not in here] if past is not None else []
        self.query_one("#composer", MultilineComposer).set_history([*others, *here])
        if not (history or active or queued or session.turns or self.rt.resumed or self._first):
            transcript.add_class("empty")
            transcript.mount(Welcome(newer_version()))
            return
        if history or active:
            for item in history:
                turn_id = str(item.get("turn_id") or "")
                user_text = str(item.get("user") or "")
                attachment_ids = [
                    str(attachment.get("id"))
                    for attachment in item.get("attachments") or []
                    if isinstance(attachment, dict) and attachment.get("id")
                ]
                if (user_text or attachment_ids or item.get("quotes")) and turn_id != shown_turn:
                    transcript.mount(UserBlock(_message_text({**item, "text": user_text})))
                    shown_turn = turn_id
                    restored = True
                for tool in item.get("tools") or []:
                    if not isinstance(tool, dict):
                        continue
                    ok = tool.get("ok")
                    view_model = ToolView(
                        key=str(tool.get("call_id") or ""),
                        name=str(tool.get("name") or "tool"),
                        arguments=tool.get("arguments") if isinstance(tool.get("arguments"), dict) else {},
                        status="done" if ok else "error" if ok is False else str(tool.get("phase") or "done"),
                        result=tool.get("data") if ok else None,
                        display=tool.get("display"),
                        error=str(tool.get("err") or ""),
                        failure=tool,
                    )
                    if not in_plan_pane(view_model):
                        transcript.mount(ToolBlock(view_model))
                    restored = True
                if item.get("assistant"):
                    transcript.mount(AssistantBlock(str(item["assistant"])))
                    restored = True
            if restored:
                transcript.mount(SystemBlock(t("history.divider")))
            if active:
                self._seed_active_turn(active)
            self._seed_queue(queued)
            transcript.regroup()
            self._follow_output()
            return
        for turn in session.turns:
            assistant_index = positions.get(turn.message_id)
            if assistant_index is None:
                continue
            user_text, attachment_ids = self._history_user_before(records, assistant_index)
            user_key = str(getattr(turn, "step_id", "") or id(turn))
            if (user_text or attachment_ids) and user_key != shown_turn:
                labels = [
                    f"[{index}] {record.filename} ({record.width}×{record.height})"
                    for index, attachment_id in enumerate(attachment_ids, 1)
                    if (record := session.attachments.get(attachment_id)) is not None
                ]
                transcript.mount(UserBlock(
                    shown_words(user_text) + ("\n🖼 " + "  ".join(labels) if labels else "")
                ))
                shown_turn = user_key
                restored = True

            assistant = records[assistant_index].message
            reasoning = assistant.get("reasoning_content") or turn.parsed.get("reasoning")
            if isinstance(reasoning, str) and reasoning.strip():
                transcript.mount(ReasoningBlock(reasoning, collapsed=True))
                restored = True

            for call_id in turn.tool_execution_ids:
                execution = session.tool_executions.get(call_id)
                if execution is None:
                    continue
                result = execution.result.to_dict() if execution.result else None
                if result is None:
                    status = "running"
                else:
                    status = "done" if result.get("ok") else "error"
                view_model = ToolView(
                    key=call_id,
                    name=execution.call.name,
                    arguments=execution.call.arguments,
                    status=status,
                    result=result.get("data") if result and result.get("ok") else None,
                    error=str(result.get("err", "")) if result and not result.get("ok") else "",
                    failure=result,
                )
                if not in_plan_pane(view_model):
                    transcript.mount(ToolBlock(view_model))
                restored = True

            answer = turn.parsed.get("final_answer")
            if answer is not None:
                transcript.mount(AssistantBlock(_json_text(answer)))
                restored = True
        if restored:
            if session.current_run_status() != "running":
                usage = session.task_usage()
                if usage.total_tokens:
                    transcript.mount(TaskUsageBlock(
                        usage_line(usage.total_tokens),
                        task_usage_detail(
                            usage.prompt_tokens,
                            usage.completion_tokens,
                            usage.total_tokens,
                        ),
                    ))
            transcript.mount(SystemBlock(t("history.divider")))
        if waiting := waiting_text(self.service):
            transcript.mount(SystemBlock(waiting))
        self._seed_queue(queued)
        transcript.regroup()
        self._follow_output()

    def _seed_active_turn(self, turn: dict[str, Any]) -> None:
        """Draw the turn in progress so that its next events continue the same blocks."""
        transcript = self._transcript()
        unfinished = f"{turn['turn_id']}:{{kind}}:{turn['segment']}"
        tools = {tool.key: tool for tool in self.renderer.tools}
        for item in turn["timeline"]:
            text = str(item.get("text") or "")
            if item["kind"] == "tool":
                block = ToolBlock(replace(tools[item["call_id"]]))
                self._tools[item["call_id"]] = block
                transcript.mount(block)
            elif item["kind"] == "reasoning":
                reasoning = ReasoningBlock(text)
                transcript.mount(reasoning)
                if item["id"] == unfinished.format(kind="reasoning"):
                    self._reasoning = reasoning
            elif item["kind"] == "wake":
                transcript.mount(SystemBlock(wake_text(item)))
            elif item.get("role") == "user":
                transcript.mount(UserBlock(_message_text(item)))
            elif item["id"] == unfinished.format(kind="assistant"):
                self._ensure_draft().set_draft(text)
            else:
                transcript.mount(AssistantBlock(text))

    def _seed_queue(self, queued: list[dict[str, Any]]) -> None:
        for item in queued:
            self._transcript().mount(UserBlock(
                _message_text({**item, "text": item.get("prompt")}), command_id=str(item.get("command_id") or ""),
            ))

    @staticmethod
    def _history_user_before(records: list[Any], assistant_index: int) -> tuple[str, list[str]]:
        for record in reversed(records[:assistant_index]):
            message = record.message
            if message.get("role") != "user":
                continue
            content = message.get("content")
            if not isinstance(content, str):
                continue
            stripped = content.lstrip()
            if stripped.startswith(("<system-reminder>", "<task-notification>")):
                continue
            if stripped.startswith("{") and any(
                key in stripped[:120]
                for key in ("tool_results", "verification_feedback")
            ):
                continue
            attachment_ids = message.get("attachments", [])
            return shown_words(content.strip(), message.get("quotes") or ()), attachment_ids if isinstance(attachment_ids, list) else []
        return "", []

    def _transcript(self) -> Transcript:
        return self.query_one("#transcript", Transcript)

    def _close_draft(self, text: str | None = None) -> None:
        draft = self._draft
        if draft is None:
            return
        if text is not None:
            draft.set_final(text)
        else:
            draft.set_classes("msg assistant")
        self._draft = None

    def _ensure_draft(self) -> AssistantBlock:
        if self._draft is None:
            self._draft = AssistantBlock(draft=True)
            self._transcript().mount(self._draft)
        return self._draft

    def _ensure_reasoning(self) -> ReasoningBlock:
        if self._reasoning is None:
            self._reasoning = ReasoningBlock()
            self._transcript().mount(self._reasoning)
        return self._reasoning

    def _end_reasoning(self) -> None:
        if self._reasoning is not None:
            self._reasoning.finish()
            self._reasoning = None

    def _follow_output(self) -> None:
        """Go to the newest output and stay there until the reader scrolls away.

        The anchor also holds when a block changes its height after it was
        shown. Scrolling back to the bottom takes it up again.
        """
        self._transcript().anchor()

    @_of_shown_session
    def on_turn_begin(self, _event: TurnBegin) -> None:
        self._close_draft()
        self._end_reasoning()
        self._refresh_status()

    @_of_shown_session
    def on_stream_refresh(self, _event: StreamRefresh) -> None:
        reasoning, content = self.renderer.consume_stream()
        if reasoning:
            self._ensure_reasoning().update_reasoning(reasoning)
        if content:
            self._end_reasoning()
            self._ensure_draft().set_draft(content)
        self._refresh_status()

    @_of_shown_session
    def on_draft_freeze(self, event: DraftFreeze) -> None:
        self._close_draft(event.text)

    @_of_shown_session
    def on_final_answer(self, event: FinalAnswer) -> None:
        self._end_reasoning()
        if self._draft is None:
            block = AssistantBlock(event.text)
            self._transcript().mount(block)
        else:
            self._close_draft(event.text)
        self._refresh_status()

    @_of_shown_session
    def on_task_usage(self, event: TaskUsage) -> None:
        self._transcript().mount(TaskUsageBlock(event.summary, event.detail))

    @_of_shown_session
    def on_tool_upsert(self, event: ToolUpsert) -> None:
        self._end_reasoning()
        tool = event.tool
        existing = self._tools.get(tool.key)
        if existing is None and in_plan_pane(tool):
            return
        if existing is None:
            block = ToolBlock(tool)
            self._tools[tool.key] = block
            self._transcript().mount(block)
            self._transcript().regroup(newest=True)
        else:
            existing.apply(tool)

    @_of_shown_session
    def on_system_notice(self, event: SystemNotice) -> None:
        transcript = self._transcript()
        last = transcript.children[-1] if transcript.children else None
        if event.code == _RETRY_NOTICE and isinstance(last, SystemBlock) and last.code == event.code:
            # Only the latest attempt matters.
            last.update(event.text)
            return
        block = SystemBlock(event.text, code=event.code)
        transcript.mount(block)
        if str(event.text).count("\n") >= transcript.size.height > 0:
            self.call_after_refresh(self._read_from_top, block)

    def _read_from_top(self, block: SystemBlock) -> None:
        """An answer longer than the window, such as /help, is read from its first line."""
        if not block.is_attached:
            return
        transcript = self._transcript()
        if not block.region.height:  # not laid out yet, so its place is unknown
            self.set_timer(0.02, lambda: self._read_from_top(block))
            return
        transcript.bring_to_top(block)

    @_of_shown_session
    def on_agent_event_notice(self, event: AgentEventNotice) -> None:
        data = event.data
        task_id = str(data.get("task_id") or "")
        if (known := self._agents.get(task_id)) is not None:
            known.apply(data)
            return
        block = self._agents[task_id] = SubagentBlock(data)
        call = self._tools.get(str(data.get("tool_call_id") or ""))
        if call is None:
            self._transcript().mount(block)
        else:
            # The same work, told better: the call's own card would only repeat it.
            self._transcript().mount(block, after=call)
            call.display = False

    @_of_shown_session
    def on_user_message(self, event: UserMessage) -> None:
        self._transcript().mount(UserBlock(event.text))
        self._follow_output()

    @_of_shown_session
    def on_session_changed(self, _event: SessionChanged) -> None:
        opened = self.directory.active(self.service.session_id) if self.directory is not None else None
        if opened is not None:
            self._show(opened)

    @_of_shown_session
    def on_status_changed(self, _event: StatusChanged) -> None:
        self._refresh_status()

    def _interrupt_for_interaction(self) -> None:
        self.post_message(InteractionNeeded())

    def on_interaction_needed(self, _event: InteractionNeeded) -> None:
        if self._draining:
            return  # it goes on with the requests of whichever session is shown
        self.run_worker(
            self._drain_interactions,
            exclusive=False,
            group="interaction",
            exit_on_error=False,
        )

    async def _drain_interactions(self) -> None:
        self._draining = True
        try:
            while True:
                hub = getattr(self.rt, "interaction_broker", None)
                # The answer goes to the session that asked, whichever is shown by then.
                service = self.service
                request = hub.poll() if hasattr(hub, "poll") else None
                if request is None:
                    break
                self._active_request = request
                try:
                    result = await self._collect(request)
                except Exception:
                    logger.exception("tui interaction failed")
                    result = None if request.kind == "ask_user" else "deny"
                if request.done.is_set():
                    # Answered in another window, or no longer asked. The dialog just went away.
                    self._active_request = None
                    continue
                assert service is not None
                try:
                    service.respond_interaction(uuid4().hex, request.request_id, result)
                except SessionServiceError:
                    # Closing cancels the modal's request on its own control
                    # channel; a late UI answer is deliberately ignored.
                    pass
                self._active_request = None
        finally:
            self._draining = False
            self._active_request = None
            hub = getattr(self.rt, "interaction_broker", None)
            if hasattr(hub, "has_pending") and hub.has_pending():
                self.run_worker(
                    self._drain_interactions,
                    exclusive=False,
                    group="interaction",
                    exit_on_error=False,
                )
            try:
                self.query_one("#composer", MultilineComposer).focus()
            except Exception:
                pass

    async def _collect(self, request: InteractionRequest) -> Any:
        payload = request.payload
        if request.kind == "permission":
            return await self.push_screen_wait(
                PermissionModal(**{key: payload[key] for key in PERMISSION_FIELDS if payload.get(key)})
            )
        if request.kind == "ask_user":
            shown = worded(payload)
            return meant(payload, await self.push_screen_wait(
                AskUserModal(
                    question=str(shown.get("question", "")),
                    context=str(shown.get("context", "")),
                    options=tuple(shown.get("options") or ()),
                )
            ))
        return "deny"

    def _close_settled_dialog(self) -> None:
        """Take a question away that was answered in another window or is no longer asked."""
        request, screen = self._active_request, self.screen
        if request is None or not request.done.is_set() or not isinstance(screen, (PermissionModal, AskUserModal)):
            return
        screen.dismiss(None if request.kind == "ask_user" else "deny")
        self.renderer.on_system_notice(t("session.request_gone"))

    def on_multiline_composer_submitted(self, event: MultilineComposer.Submitted) -> None:
        value = event.value.strip()
        if not value:
            return
        if value in {"/exit", "/quit"}:
            self._request_quit()
            return
        past = self._prompt_history()
        if past is not None:
            past.add(value)
        if value == "/help":
            self.renderer.on_system_notice(tui_help_text())
            return
        if value == "/connect":
            self._connect_provider()
            return
        if value in {"/voice", "/voice retry"}:
            self._dictation.command(value.partition(" ")[2])
            return
        action = interpret_control(value)
        if action is not None and action.name in _PICKED and not action.argument and self.service is not None:
            self.run_worker(self._pick(action), group="session-control", exit_on_error=False)
            return
        if action is not None and action.name == "new":
            self._open_other(environment=action.argument or "local")
            return
        if action is not None and action.name == "resume":
            if action.argument:
                self._open_other(resume=action.argument)
            else:
                self.run_worker(self._choose_resume(), group="session-control")
            return
        if action is not None and action.name == "close":
            self._close_viewed()
            return
        if action is not None and action.name == "exit":
            self._request_quit()
            return
        if action is not None and action.name == "background":
            self._go_to_background()
            return
        if action is not None and action.name == "model":
            if action.argument:
                self._set_model(action.argument)
            else:
                self.run_worker(self._choose_model(), group="session-control")
            return
        if action is not None and action.name == "rewind":
            self.run_worker(self._rewind(action), group="session-control", exit_on_error=False)
            return
        if action is not None:
            self._run_control(action)
            return
        if value == "/language" or value.startswith("/language "):
            self._set_language(value.removeprefix("/language").strip())
            return
        assert self.service is not None
        composer = self.query_one("#composer", MultilineComposer)
        if value.startswith("/"):
            known = [command.name for command in tui_slash_commands()]
            unknown = unknown_command(value, [*known, *(f"/{skill['id']}" for skill in self.service.skills()),
                                             *(command.name for command in self._mcp_prompts())])
            if unknown:
                self.renderer.on_system_notice(t("tui.command.unknown", command=unknown))
                composer.give_back(value)
                return
        if show_joined_history(self.renderer, self.service, value):
            return
        documents, self._documents = self._documents, []
        self._transcript().mount(block := UserBlock(value, command_id=own_command_id()))
        self._follow_output()
        images = composer.images.of(value)
        # A prompt of an MCP server is asked for first, which may take a while. So may storing images.
        if images or getattr(self.rt.session_state, "history_items", None) is not None or value.lower().startswith(f"/{MCP_TOOL_PREFIX}"):
            self.run_worker(self._send_elsewhere(self.service, value, images, documents, block), exit_on_error=False)
            return
        self._send(self.service, value, documents, block)

    def copy_to_clipboard(self, text: str) -> None:
        """Copy marked text. Some terminals, such as the one of macOS, do not do it when a program asks."""
        self._clipboard = text
        if not copy_text(text):
            super().copy_to_clipboard(text)

    def _prompt_history(self) -> PromptHistory | None:
        root = getattr(getattr(self.rt, "session_state", None), "project_root", None)
        return prompt_history(root) if root is not None else None

    def _mcp_prompts(self) -> tuple[SlashCommand, ...]:
        """What the MCP servers of this session offer to type."""
        return mcp_prompt_commands(getattr(self.service, "mcp_servers", list)())

    def _send(self, service: Any, value: str, documents: list[str], block: UserBlock) -> None:
        try:
            send_typed(service, value, block.command_id, **({"document_ids": documents} if documents else {}))
        except SessionServiceError as exc:
            self._not_sent(exc, value, documents, block)
        self._refresh_status()

    async def _send_elsewhere(
        self, service: Any, value: str, images: list[tuple[str, bytes]], documents: list[str], block: UserBlock,
    ) -> None:
        async with self._sending:  # in the order they were typed
            try:
                await asyncio.to_thread(
                    send_typed, service, value, block.command_id, images,
                    **({"document_ids": documents} if documents else {}),
                )
            except SessionServiceError as exc:
                self._not_sent(exc, value, documents, block)
        self._refresh_status()

    def _not_sent(self, exc: Exception, value: str, documents: list[str], block: UserBlock) -> None:
        """Give the message back to the person."""
        self.renderer.on_system_notice(error_text(exc))
        self._documents = [*documents, *self._documents]
        block.remove()
        self.query_one("#composer", MultilineComposer).give_back(value)

    def _run_control(self, action: ControlAction) -> None:
        assert self.service is not None
        waiting = self._waiting_messages() if action.name == "stop_all" else set()
        try:
            if action.name in {"copy", "export"}:
                # Not the method of this app: it would try the clipboard here again.
                self.renderer.on_system_notice(
                    take_out(self.service, self.rt.session_state, action, super().copy_to_clipboard))
                return
            result = apply_control(self.service, action, plan_prompt=t("plan.start_message"))
        except (SessionServiceError, ValueError, OSError) as exc:
            self.renderer.on_system_notice(error_text(exc))
            return
        if action.name == "cancel_queued" and result.get("cancelled"):
            waiting = {str(result["cancelled"].get("command_id"))}
        self._take_back(waiting)
        if action.name == "document":
            self._documents.append(str(result["id"]))
            text = t("control.reference", listing=result["filename"])
        else:
            text = control_text(action, result, self.service.summary())
        if text:
            self.renderer.on_system_notice(text)
        self._refresh_status()

    def _waiting_messages(self) -> set[str]:
        """The ids of the messages still in the queue."""
        listed = getattr(self.service, "queued_messages", list)()
        return {str(item.get("command_id")) for item in listed}

    def _take_back(self, command_ids: set[str]) -> None:
        """Messages removed from the queue were never sent, so they leave the conversation."""
        for block in self.query(UserBlock):
            if block.command_id in command_ids:
                block.remove()

    async def _pick(self, action: ControlAction) -> None:
        """A list for ``/permission``, ``/mode``, ``/effort`` or ``/work`` without a value."""
        assert self.service is not None
        summary = self.service.summary()
        if action.name == "effort":
            if not summary["takes_effort"]:
                self._run_control(action)  # says so
                return
            title, current = t("effort.title"), str(summary["reasoning_effort"])
            options = effort_options(summary)
        elif action.name == "work":
            found = self.service.works()
            title, current = t("control.work.title"), found["current"] or DEFAULT_WORK
            options = [(DEFAULT_WORK, "Wright", t("control.work.default"))]
            options += [(row["id"], row["name"], row["description"]) for row in found["works"]]
        else:
            title, current = t(f"control.{action.name}.title"), str(summary[_PICKED[action.name]])
            values = ("agent", "plan", "ask") if action.name == "mode" else ("default", "acceptEdits", "auto", "bypass")
            options = [(value, mode_name(value), t(f"control.{action.name}.{value}")) for value in values]
        chosen = await self.push_screen_wait(PickModal(f"/{action.name}", title, options, current))
        if chosen:
            self._run_control(replace(action, argument=chosen))

    def _connect_provider(self) -> None:
        """Hand the terminal to the questions about provider and key, as on the first start."""
        try:
            with self.suspend():
                said = connect_provider_beside_a_loop(str(self.service.summary().get("model") or "") if self.service is not None else "")
        except SuspendNotSupported:
            said = t("cli.connect.unavailable")
        if said:
            self.renderer.on_system_notice(said)

    def _set_language(self, raw: str) -> None:
        """Change interface copy without rebuilding the agent or clearing the session."""
        if not raw:
            self.renderer.on_system_notice(
                t("tui.language.current", language=language_label())
            )
            self._refresh_status()
            return
        if raw not in {"en", "zh-CN"}:
            self.renderer.on_system_notice(t("tui.language.invalid"))
            return
        set_locale(raw, persist=True)
        self.renderer.on_system_notice(
            t("tui.language.updated", language=language_label(raw))
        )
        self._refresh_status()
        try:
            for block in self.query(ToolBlock):
                tool = getattr(block, "tool", None)
                if tool is not None:
                    block.apply(tool)
            for block in self.query(ReasoningBlock):
                refresh = getattr(block, "refresh_language", None)
                if callable(refresh):
                    refresh()
            for row in self.query(GroupRow):
                row.draw()
            self.query_one(Activity).refresh_language()
            for page in self.query(Welcome):
                page.refresh(recompose=True)
        except Exception:
            pass

    def _open_other(self, *, environment: str | None = None, resume: str | None = None) -> None:
        """Open or resume a session and show it. The previous session stays open.

        One that is still open here is shown as it is, with the work it is doing.
        """

        directory = self.directory
        if directory is None or self.service is None:
            self.renderer.on_system_notice(t("tui.no_sessions"))
            return
        if resume is not None and resume == self.service.session_id:
            self.renderer.on_system_notice(t("session.already_shown", session_id=resume))
            return
        try:
            opened = directory.active(resume) if resume is not None else None
            if opened is None:
                opened = directory.open(
                    environment=environment,
                    resume=resume,
                    model=str(self.service.summary().get("model") or "") or None,
                    interaction_broker=InteractionHub(),
                )
        except Exception as exc:
            self.renderer.on_system_notice(error_text(exc))
            return
        self._show(opened)
        if getattr(opened, "attached", False):
            return
        self.renderer.on_system_notice(
            f"{opened.session_id}  {opened.runtime.session_state.environment}"
        )

    def _show(self, opened: Any) -> None:
        previous = self.rt
        if self._listener_id:
            detach_renderer(previous.publisher, self._listener_id)
        hub = getattr(previous, "interaction_broker", None)
        if hub is not None and hasattr(hub, "bind_collector"):
            hub.bind_collector(interrupt=lambda: None)
        self._other_documents[previous.session_state.session_id] = self._documents
        self._documents = self._other_documents.pop(opened.session_id, [])
        self.rt = opened.runtime
        self.service = opened.service
        # A renderer of its own: what the previous one still has queued is not drawn here.
        renderer = TUIRenderer()
        renderer.attach(self)
        renderer.notifier = self.renderer.notifier
        self.renderer.detach()
        self.renderer = renderer
        self._listener_id, view = rejoin_renderer(opened.service, renderer, reload=renderer.request_redraw)
        viewed = getattr(self.rt, "interaction_broker", None)
        if viewed is not None and hasattr(viewed, "bind_collector"):
            viewed.bind_collector(interrupt=self._interrupt_for_interaction)
        try:
            self._transcript().remove_children()
        except Exception:
            pass
        self._draft = None
        self._reasoning = None
        self._tools = {}
        self._agents = {}
        self._seed_history(view)
        if getattr(opened, "attached", False):
            renderer.on_system_notice(joined_text(opened))
        self._refresh_status()
        if viewed is not None and getattr(viewed, "has_pending", lambda: False)():
            self.post_message(InteractionNeeded())

    def _close_viewed(self) -> None:
        directory = self.directory
        if directory is None or self.service is None:
            self._request_quit()
            return
        current = self.service.session_id
        directory.close(current)
        other = directory.other_active(current)
        if other is not None:
            self._show(other)
        else:
            self._open_other(environment="local")
        self._other_documents.pop(current, None)
        self.renderer.on_system_notice(t("tui.session_closed", session_id=current))

    async def _choose_resume(self) -> None:
        if self.service is None:
            self.renderer.on_system_notice(t("tui.no_sessions"))
            return
        sessions = other_sessions(self.service)
        if not sessions:
            self.renderer.on_system_notice(t("tui.no_sessions"))
            return
        session_id = await self.push_screen_wait(ResumeModal(sessions))
        if session_id:
            self._open_other(resume=str(session_id))

    async def _rewind(self, action: ControlAction) -> None:
        """Go back to before a message, asking for what the command left open."""
        service = self.service
        assert service is not None
        try:
            result = await asyncio.to_thread(apply_control, service, action)
            if not action.argument and result["points"]:
                number = await self.push_screen_wait(RewindModal(result["points"]))
                if number is None:
                    return
                result = await asyncio.to_thread(apply_control, service, replace(action, argument=str(number)))
            if result.get("plan") and not result.get("taken"):
                point, plan = result["point"], result["plan"]
                choice = await self.push_screen_wait(RewindFilesModal(point, plan))
                if choice is None:
                    return
                result = await asyncio.to_thread(rewind_to, service, point, plan, files=choice == "files")
        except (SessionServiceError, ValueError, OSError) as exc:
            self.renderer.on_system_notice(error_text(exc))
            return
        if self.service is not service:
            return  # another session was opened meanwhile
        taken = result.get("taken")
        if taken:
            opened = self.directory.active(service.session_id) if self.directory is not None else None
            if opened is not None:
                self._show(opened)  # now, so that the notice below comes after what is left
            composer = self.query_one("#composer", MultilineComposer)
            composer.set_text("\n".join(part for part in (taken["prompt"], composer.text) if part.strip()))
        self.renderer.on_system_notice(control_text(action, result, {}))
        self._refresh_status()

    async def _choose_model(self) -> None:
        if not self._model_change_available():
            return
        current = str(self.service.summary()["model"]) if self.service is not None else str(self.rt.llm.model)
        if self.service is not None:
            choices = self.service.model_choices()
        else:
            choose = getattr(self.rt, "model_choices", None)
            settings = getattr(self.rt, "settings", None)
            choices = (
                tuple(choose()) if callable(choose)
                else available_models("", settings.llm.models if settings is not None else ())
            )
        model = await self.push_screen_wait(ModelModal(choices, current))
        if model:
            self._set_model(model)

    def _model_change_available(self) -> bool:
        if self.service is not None and self.service.summary().get("execution") != "idle":
            self.renderer.on_system_notice(t("tui.controls_idle"))
            return False
        return True

    def _set_model(self, model: str) -> None:
        if not self._model_change_available() or not model:
            return
        current = (
            str(self.service.summary()["model"])
            if self.service is not None else str(self.rt.llm.model)
        )
        try:
            if self.service is None:
                set_session_model(self.rt, model)
            else:
                self.service.set_model(model)
        except SessionServiceError as exc:
            self.renderer.on_system_notice(error_text(exc))
            return
        if model != current:
            self.renderer.on_system_notice(t("tui.model_changed", current=current, model=model))
        self._refresh_status()

    def on_multiline_composer_slash_changed(
        self, event: MultilineComposer.SlashChanged,
    ) -> None:
        query = active_mention_query(event.text)
        directory = self.directory
        if query is not None and directory is not None:
            self._mentions = list(directory.search_references(query))[:8]
            self._mention_index = min(self._mention_index, max(0, len(self._mentions) - 1))
            self._slash_completion.update("")
            self._render_mention_suggestions()
            return
        self._mentions = []
        self._complete_command(event.text)
        self._render_slash_suggestions()

    def _complete_command(self, text: str) -> None:
        self._completed_text = text
        typing_command = text.startswith("/") and self.service is not None
        self._slash_completion.update(
            text, self.service.skills() if typing_command else (), self._mcp_prompts() if typing_command else (),
        )

    def on_multiline_composer_slash_navigate(
        self, event: MultilineComposer.SlashNavigate,
    ) -> None:
        if self._mentions:
            self._mention_index = (self._mention_index + event.offset) % len(self._mentions)
            self._render_mention_suggestions()
            return
        self._slash_completion.move(event.offset)
        self._render_slash_suggestions()

    def on_multiline_composer_slash_complete(
        self, _event: MultilineComposer.SlashComplete | MultilineComposer.SlashAccepted,
    ) -> None:
        if self._mentions and self.service is not None:
            self._insert_mention(str(self._mentions[self._mention_index].get("path") or ""))
            return
        command = self._slash_completion.selected
        if command is None:
            return
        composer = self.query_one("#composer", MultilineComposer)
        composer.set_text(f"{command.name} ")
        composer.focus()

    def _insert_mention(self, path: str) -> None:
        """Put the chosen file into the sentence, where it can still be read and deleted."""
        composer = self.query_one("#composer", MultilineComposer)
        query = active_mention_query(composer.text) or ""
        before = composer.text[: len(composer.text) - len(query) - 1]
        if "]" in path:
            # ``@[path]`` ends at the first bracket, so such a file is attached by its identity.
            assert self.service is not None
            try:
                self.service.stage_reference(path)
            except SessionServiceError as exc:
                self.renderer.on_system_notice(error_text(exc))
                return
            composer.set_text(f"{before}{path} ")
        else:
            composer.set_text(f"{before}@[{path}] ")
        self._mentions = []
        self._render_slash_suggestions()
        self._refresh_status()
        composer.focus()

    def on_multiline_composer_slash_accepted(
        self, event: MultilineComposer.SlashAccepted,
    ) -> None:
        if self._mentions:
            self.on_multiline_composer_slash_complete(event)
            return
        composer = self.query_one("#composer", MultilineComposer)
        if composer.text != self._completed_text:
            # Enter came before the menu had followed the last keys.
            self._complete_command(composer.text)
        text, runs = self._slash_completion.accept(composer.text)
        composer.set_text(text)
        if runs:
            composer.submit_text()

    def on_multiline_composer_slash_dismissed(
        self, _event: MultilineComposer.SlashDismissed,
    ) -> None:
        self._mentions = []
        self._slash_completion.update("")
        self._completed_text = self.query_one("#composer", MultilineComposer).text
        self._render_slash_suggestions()

    def _render_mention_suggestions(self) -> None:
        suggestions = self.query_one("#slash-suggestions", Static)
        composer = self.query_one("#composer", MultilineComposer)
        composer.set_slash_menu_open(bool(self._mentions))
        suggestions.display = bool(self._mentions)
        if not self._mentions:
            suggestions.update("")
            return
        lines = [
            f"{'❯' if selected else ' '} {item.get('path')}"
            for selected, item in menu_window(self._mentions, self._mention_index)
        ]
        suggestions.update(Content("\n").join([Content("\n".join(lines)), Content("  ") + key_line(t("tui.slash_hint"))]))

    def _render_slash_suggestions(self) -> None:
        suggestions = self.query_one("#slash-suggestions", Static)
        matches = self._slash_completion.matches
        self.query_one("#composer", MultilineComposer).set_slash_menu_open(bool(matches))
        suggestions.display = bool(matches)
        if not matches:
            suggestions.update("")
            return
        width = max(10, *(len(command.name) for _, command in self._slash_completion.window()))
        lines = [
            f"{'❯' if selected else ' '} {command.name:<{width}} {' '.join(command.description.split())}"
            for selected, command in self._slash_completion.window()
        ]
        place = f"{self._slash_completion.selected_index + 1}/{len(matches)}  │  " if len(matches) > len(lines) else ""
        suggestions.update(Content("\n").join([Content("\n".join(lines)), Content.styled(f"  {place}", GRAY) + key_line(t("tui.slash_hint"))]))

    def _request_quit(self) -> None:
        if self._can_leave and self._working_here():
            self.run_worker(self._ask_about_work(), group="session-control", exclusive=True, exit_on_error=False)
            return
        self._quit()

    def _working_here(self) -> bool:
        return self.directory is not None and bool(self.directory.working_sessions())

    async def _ask_about_work(self) -> None:
        """Work goes on in the background, ends, or the person stays."""
        if not await asyncio.to_thread(self.directory.keeps_working):
            self._quit()
            return
        answer = await self.push_screen_wait(PickModal("/exit", t("background.ask"), [
            ("keep", t("background.ask.keep"), t("background.ask.keep_hint")),
            ("stop", t("background.ask.stop"), t("background.ask.stop_hint")),
            ("cancel", t("background.ask.cancel"), ""),
        ], ""))
        if answer in {"keep", "stop"}:
            self.leaves_work = answer == "keep"
            self._quit()

    def _go_to_background(self) -> None:
        if self._joined_elsewhere():
            self._quit()  # it runs in another process, whatever happens here
        elif not self._can_leave:
            self.renderer.on_system_notice(t("background.unsupported"))
        elif not self._working_here():
            self.renderer.on_system_notice(t("background.nothing"))
        else:
            self.leaves_work = True
            self._quit()

    def _joined_elsewhere(self) -> bool:
        return self.directory is not None and self.service is not None and self.directory.runs_elsewhere(self.service.session_id)

    def _quit(self) -> None:
        if self.directory is None and self.service is not None:
            self.service.close(wait_timeout=0)
        self.exit()

    async def action_quit(self) -> None:
        self._request_quit()

    def action_interrupt(self) -> None:
        """Ctrl+C clears the message, else stops the turn, else offers to quit; twice in a row quits."""
        if self._dictation.active:
            self._dictation.cancel()
            return
        now = time.monotonic()
        if now < self._quit_until:
            self._request_quit()
            return
        self._quit_until = now + _QUIT_SECONDS
        composer = self.query_one("#composer", MultilineComposer)
        if composer.text.strip():
            composer.remember(composer.text)
            composer.clear()
        elif not self.rt.agent_idle.is_set():
            self.action_stop_turn()
        self.notify(t("tui.quit_again"), timeout=_QUIT_SECONDS)

    def action_stop_turn(self) -> None:
        if self.rt.agent_idle.is_set():
            self.renderer.on_system_notice(t("tui.nothing_to_stop"))
            return
        assert self.service is not None
        try:
            self.service.stop_current(own_command_id())
        except SessionServiceError as exc:
            self.renderer.on_system_notice(error_text(exc))
            return
        screen = self.screen
        if isinstance(screen, PermissionModal):
            screen.dismiss("deny")
        elif isinstance(screen, AskUserModal):
            screen.dismiss(None)
        self._refresh_status()  # says that it is stopping; the end of the turn says that it stopped

    def on_transcript_passed(self, event: Transcript.Passed) -> None:
        self.query_one(Asked).show(event.message)

    def on_asked_chosen(self, event: Asked.Chosen) -> None:
        self._transcript().bring_to_top(event.message)

    def action_toggle_plan(self) -> None:
        if not self.query_one(PlanPane).toggle():
            self.notify(t("tui.plan.none"), timeout=_QUIT_SECONDS)

    def on_transcript_typed(self, event: Transcript.Typed) -> None:
        """Typing goes on in the message box, wherever the keyboard was."""
        composer = self.query_one("#composer", MultilineComposer)
        composer.focus()
        if event.text:
            composer.insert(event.text)

    def on_transcript_copied(self, event: Transcript.Copied) -> None:
        self.copy_to_clipboard(event.text)
        self.notify(t("tui.copied"), timeout=_QUIT_SECONDS)

    def on_transcript_viewed(self, event: Transcript.Viewed) -> None:
        self.push_screen(EntryViewer(event.entry))

    def on_multiline_composer_page_turned(self, event: MultilineComposer.PageTurned) -> None:
        transcript = self._transcript()
        transcript.scroll_page_up(animate=False) if event.step < 0 else transcript.scroll_page_down(animate=False)

    def on_welcome_row_chosen(self, event: WelcomeRow.Chosen) -> None:
        """A command runs; a sentence is put in the box, to be sent or changed."""
        composer = self.query_one("#composer", MultilineComposer)
        composer.focus()
        if event.send:
            composer.post_message(MultilineComposer.Submitted(event.text))
        else:
            composer.set_text(event.text)

    def on_multiline_composer_escape_pressed(self) -> None:
        self._escape()

    def _escape(self) -> None:
        """Esc stops the turn. When nothing runs, twice clears the message, or goes back to an earlier one."""
        if self._dictation.active:
            self._dictation.cancel()
            return
        if not self.rt.agent_idle.is_set():
            self.action_stop_turn()
            return
        composer = self.query_one("#composer", MultilineComposer)
        now, written = time.monotonic(), bool(composer.text.strip())
        if now >= self._escape_until:
            self._escape_until = now + _ESCAPE_SECONDS
            if written:
                self.notify(t("tui.escape_again"), timeout=_ESCAPE_SECONDS)
            return
        self._escape_until = 0.0
        if written:
            composer.remember(composer.text)
            composer.stash(comes_back=False)
        elif self.service is not None:
            self.run_worker(self._rewind(ControlAction("rewind")), group="session-control", exit_on_error=False)

    def on_multiline_composer_mode_stepped(self) -> None:
        assert self.service is not None
        try:
            action, result = cycle_mode(self.service)
        except SessionServiceError as exc:
            self.notify(error_text(exc), severity="warning", markup=False)
            return
        # Under the message box: a notification would cover what is being typed.
        self._mode_hint = Text(control_text(action, result, self.service.summary()))
        if self._mode_hint_timer is not None:
            self._mode_hint_timer.stop()
        self._mode_hint_timer = self.set_timer(_MODE_HINT_SECONDS, self._show_keys_hint)
        self._refresh_status()

    def _show_keys_hint(self) -> None:
        self._mode_hint = None
        self._refresh_status()

    def action_stop_all(self) -> None:
        if self.service is None:
            return
        waiting = self._waiting_messages()
        try:
            self.service.stop_all(own_command_id())
        except SessionServiceError as exc:
            self.renderer.on_system_notice(error_text(exc))
            return
        self._take_back(waiting)
        self.renderer.on_system_notice(t("tui.stopping_all"))
        self._refresh_status()

    def action_toggle_tools(self) -> None:
        self._transcript().show_all()

    def action_edit_message(self) -> None:
        """Hand the terminal to the person's editor with the message in it. Wright keeps working meanwhile."""
        composer = self.query_one("#composer", MultilineComposer)
        edited, problem = None, None
        try:
            with self.suspend():
                # An error must not leave the block, or the screen would never come back.
                try:
                    edited = edit_text(composer.message)
                except EditorUnavailable as exc:
                    problem = t("tui.editor.unavailable", editor=exc)
                except (OSError, UnicodeError) as exc:
                    problem = str(exc)
        except SuspendNotSupported:
            problem = t("tui.editor.no_terminal")
        if problem:
            self.notify(problem, severity="error", markup=False)
        elif edited is not None:
            composer.set_text(edited)
        composer.focus()

    def action_dictate(self) -> None:
        if len(self.screen_stack) == 1:
            self.query_one("#composer", MultilineComposer).focus()
            self._dictation.press()

    def _end_dictation(self) -> bool:
        """Enter ends a recording instead of sending the message its words are missing from."""
        self._dictation.finish()
        return self._dictation.active

    def _place(self) -> tuple[Path | None, Path | None]:
        state = getattr(self.rt, "session_state", None)
        workspace = getattr(state, "workspace_dir", None)
        return getattr(state, "project_root", None) or workspace, workspace

    def _show_voice(self, line: str | None) -> None:
        self._voice_line = line
        if not self.is_running:
            return
        if line is None:
            self._refresh_status()
        else:
            self.query_one("#composer-hint", Static).update(key_line(line))

    def _write_spoken(self, text: str) -> None:
        composer = self.query_one("#composer", MultilineComposer)
        composer.move_cursor(composer.replace(text, *composer.selection).end_location)

    def action_search_history(self) -> None:
        past = self._prompt_history()

        def use(text: str | None) -> None:
            composer = self.query_one("#composer", MultilineComposer)
            if text is not None:
                composer.remember(composer.text.strip())
                composer.set_text(text)
            composer.focus()

        self.push_screen(HistorySearchModal(past.entries() if past is not None else []), use)

    def action_palette(self) -> None:
        self._complete_command("/")  # the commands, with the skills and prompts of this session
        items = palette_items(self._slash_completion.matches)
        self._slash_completion.update("")

        async def run(item: PaletteItem | None) -> None:
            composer = self.query_one("#composer", MultilineComposer)
            composer.focus()
            if item is None:
                return
            if item.command is None:
                await self.run_action(item.action)
            elif needs_argument(item.command):
                if composer.text.strip():
                    composer.stash(comes_back=True)
                composer.set_text(f"{item.command.name} ")
            else:  # beside the message box, which may hold a message half written
                composer.post_message(MultilineComposer.Submitted(item.command.name))

        self.push_screen(PaletteModal(items), run)

    def action_set_aside(self) -> None:
        self.query_one("#composer", MultilineComposer).action_stash()

    def action_scroll_end(self) -> None:
        self._follow_output()

    def on_key(self, event: Key) -> None:
        focused = self.focused
        if focused is not None and getattr(focused, "id", None) == "transcript":
            if event.key == "escape":
                event.prevent_default()
                event.stop()
                self._escape()

    def _session_title(self) -> str:
        """The name of the session, once it has one of its own."""
        state = self.rt.session_state
        return "" if is_unlabeled(state) else " ".join(state.display_title().split())[:60]

    def _refresh_status(self) -> None:
        try:
            self._close_settled_dialog()
            if self.service is not None:
                view = self.service.view()
                execution = str(view.get("execution") or "idle")
                idle = execution == "idle"
                context_tokens = int(view.get("context_tokens") or 0)
                context_limit = view.get("context_limit")
                plan = view.get("plan_brief")
                steps = view.get("plan_steps") or []
                model = str(view.get("model") or "")
                ws_dir = view.get("workspace_dir")
                pending = view.get("draft_attachments") or []
                staged = view.get("staged_references") or []
                queue_reason = queue_text(view)
                background = int(view.get("background_commands") or 0)
                goal = view.get("goal")
                # Modes other than the usual ones change what Wright may do, so they stay in sight.
                planning = "plan" in (view.get("interaction_mode"), view.get("permission_mode"))
                modes = list(dict.fromkeys(
                    mode_name(str(view.get(key)))
                    for key, usual in (("interaction_mode", "agent"), ("permission_mode", "default"))
                    if view.get(key) not in (None, usual)
                ))
            else:
                idle_event = getattr(self.rt, "agent_idle", None)
                idle = idle_event is None or idle_event.is_set()
                execution = "idle" if idle else "running"
                context_tokens = context_used(self.rt.session_state)
                context_limit = getattr(getattr(self.rt, "agent", None), "context_limit", None)
                plan = plan_brief(self.rt.session_state)
                steps = plan_steps(self.rt.session_state)
                model = str(getattr(getattr(self.rt, "llm", None), "model", "") or "")
                ws_dir = getattr(self.rt.session_state, "workspace_dir", None)
                drafts = getattr(self.rt, "draft_attachments", None)
                pending = drafts.summaries() if drafts is not None else []
                staged = []
                queue_reason = ""
                background = 0
                modes, planning, goal = [], False, None
            self.query_one(Activity).follow(self.renderer, execution)
            pane = self.query_one(PlanPane)
            pane.follow(steps, idle=idle)
            waiting = set() if idle or self.service is None else self._waiting_messages()
            for block in self.query(UserBlock):
                block.show_waiting(bool(block.command_id) and block.command_id in waiting)
            composer = self.query_one("#composer", MultilineComposer)
            composer.placeholder = t("tui.placeholder_idle") if idle else t("tui.placeholder_busy")
            hint = self.query_one("#composer-hint", Static)
            in_transcript = getattr(self.focused, "id", None) == "transcript"
            shown_keys = "tui.hint_scroll" if in_transcript else "tui.hint" if idle else "tui.hint_busy"
            keys = fitting_keys(t(shown_keys), hint.content_size.width or self.size.width)
            hint.update(key_line(self._voice_line) if self._voice_line else self._mode_hint or key_line(keys))
            mark = self.query_one("#prompt-mark", Static)
            own_command = composer.text.startswith("!")
            mark.set_class(own_command, "command")
            context, tooltip, context_class = _context_ring(context_tokens, context_limit)
            meta_parts = []
            if goal and goal["status"] != "done":
                meta_parts.append(f"{t('tui.status.goal')} {t('goal.turns', count=goal['turns'])}" if goal["status"] == "active" else goal_state(goal))
            if plan:  # the pane names the step
                meta_parts.append(plan_progress({**plan, "current": ""} if pane.display else plan))
            if execution == "queued" and queue_reason:
                meta_parts.append(queue_reason)
            elif execution == "waiting_for_input":
                meta_parts.append(t("tui.status.waiting"))
            if background:
                meta_parts.append(t("tui.status.background", count=background))
            if execution in {"closing", "closed"}:
                meta_parts.append(t(f"tui.status.{execution}"))
            box = self.query_one("#composer-box")
            # The box parses its captions as markup, and neither is ours.
            box.border_subtitle = escape(" · ".join(part for part in (model, *modes) if part))
            stashed = t("tui.stashed") if composer.has_stash else ""
            box.border_title = escape(" · ".join(part for part in (stashed, self._session_title()) if part))
            box.set_class(planning, "plan")
            folder = Path(ws_dir) if ws_dir else Path.cwd()
            branch = head_branch(folder) or ""
            self.query_one("#branch", Static).update(branch)
            self.query_one("#branch").display = bool(branch)
            self.query_one("#workspace", Static).update(_short_path(folder))
            self.query_one("#status-meta", Static).update("  ·  ".join(meta_parts))
            attachment_bar = self.query_one("#attachments", Static)
            if pending:
                def _attached(record: Any) -> tuple[Any, Any, Any]:
                    if isinstance(record, dict):
                        return record.get("filename"), record.get("width"), record.get("height")
                    return record.filename, record.width, record.height

                listing = "  ".join(
                    f"[{index}] {filename} ({width}×{height})"
                    for index, record in enumerate(pending, 1)
                    for filename, width, height in [_attached(record)]
                )
            else:
                listing = ""
            ref_listing = "  ".join(
                f"@{item.get('path')}" for item in staged if isinstance(item, dict) and item.get("path")
            )
            shown = "  ".join(part for part in (listing, ref_listing) if part)
            if shown:
                attachment_bar.update(shown)
                attachment_bar.display = True
            else:
                attachment_bar.display = False
            indicator = self.query_one("#context", Static)
            indicator.update(context)
            indicator.tooltip = tooltip
            indicator.set_class(context_class == "warning", "warning")
        except Exception:
            pass


def _short_path(folder: Path) -> str:
    """The folder from home on. Of a long path the end counts."""
    try:
        shown = Path("~") / folder.relative_to(Path.home())
    except ValueError:
        shown = folder
    return str(shown) if len(str(shown)) <= _PATH_LENGTH else str(Path("…", *shown.parts[-2:]))


def _message_text(item: dict[str, Any]) -> str:
    """A message on its way, with its images named."""
    labels = [
        f"[{index}] {image.get('filename')} ({image.get('width')}×{image.get('height')})"
        for index, image in enumerate(item.get("attachments") or [], 1)
    ]
    return shown_words(str(item.get("text") or ""), item.get("quotes") or ()) + ("\n🖼 " + "  ".join(labels) if labels else "")


def run_tui(args: Any) -> None:
    home = TerminalHome(getattr(args, "launcher", None))
    home.watch()
    require_interactive_tty()
    from ...application.session.directory import SessionDirectory, SessionDirectoryError

    first = first_message(args)
    workspace = resolved(getattr(args, "workspace", None) or Path.cwd())
    try:
        directory = SessionDirectory(
            workspace,
            capacity=int(getattr(args, "web_capacity", 4) or 4),
            base_args=args,
            assemble=assemble_runtime,
            interface="tui",
            operations=session_operations,
        )
    except SessionDirectoryError as exc:
        raise SystemExit(error_text(exc)) from exc
    renderer = TUIRenderer()
    hub = InteractionHub()
    try:
        opened = open_with_model(lambda: directory.open(
            environment=getattr(args, "environment", None),
            model=getattr(args, "model", None),
            resume=getattr(args, "resume", None),
            continue_latest=bool(getattr(args, "continue_latest", False)),
            interaction_broker=hub,
            resume_chooser=choose_resume_session,
            fork=bool(getattr(args, "fork_session", False)),
        ), workspace)
    except SessionDirectoryError as exc:
        directory.shutdown()
        raise SystemExit(open_error_text(exc, workspace)) from exc
    joined = opened if opened.attached else None
    if joined is not None and getattr(args, "model", None):
        try:
            joined.service.set_model(args.model)
        except SessionServiceError as exc:
            joined.close()
            directory.shutdown()
            raise SystemExit(error_text(exc)) from exc
    listener_id = None if joined is not None else attach_renderer(
        opened.publisher, renderer, session=opened.runtime.session_state, reload=renderer.request_redraw,
    )
    settings = load_settings(workspace)
    keep = settings.session.keep_running and not getattr(args, "no_session_persistence", False)
    app = WrightTUI(
        opened.runtime,
        renderer=renderer,
        service=opened.service,
        directory=directory,
        listener_id=listener_id,
        joined=joined,
        first=first,
        can_leave=keep and home.can_leave,
    )
    app.notify_with(settings.ui.terminal_notifications)
    preload_model_sdk(
        workspace, model=getattr(args, "model", None), transport=getattr(args, "transport", None),
    )

    def goodbye() -> str:
        session_id = app.rt.session_state.session_id
        if still_running_elsewhere(directory, session_id):
            return t("session.left", session_id=session_id)
        if app.rt.session_state.message_records and not getattr(args, "no_session_persistence", False):
            return session_saved_text(args, session_id, "tui")
        return ""

    if keep:
        home.on_lost = lambda: app.call_from_thread(app.exit)
    try:
        with drawn_terminal(full_screen=True):
            app.run()
    finally:
        end_interface(directory, workspace, home, leave=app.leaves_work, keep=keep, goodbye=goodbye)
