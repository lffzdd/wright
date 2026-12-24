"""Fullscreen TUI renderer: Agent events → Textual messages, tests without an App.

Does not reuse ConsoleRenderer Live / freeze / prompt_toolkit. Input and
permission collection belong to the Textual app, not this class.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any

from rich.text import Text

from ...domain.model.tool import ToolCall, ToolResult
from ..i18n import agent_failure_text, format_issues, t
from ..rendering.contracts import Renderer
from .format import usage_line
from .messages import (
    AgentEventNotice,
    DraftFreeze,
    FinalAnswer,
    SessionChanged,
    StatusChanged,
    StreamRefresh,
    SystemNotice,
    TaskUsage,
    ToolUpsert,
    TurnBegin,
    UserMessage,
)
from .view_models import (
    ToolView,
    stringify_answer,
    tool_call_args,
    tool_call_id,
    tool_call_name,
    tool_view,
)


def _started_at(value: str) -> float | None:
    """The monotonic time of a wall-clock one, which may come from another process."""
    try:
        started = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return time.monotonic() - max(0.0, (datetime.now(timezone.utc) - started).total_seconds())


class TUIRenderer(Renderer):
    """Projects Agent `on_*` callbacks into Textual messages.

    Safe without an attached App: tests can read `content`, `tools`, `final_answer`.
    """

    _attached = 0

    def __init__(self) -> None:
        self._target: Any | None = None
        self._closed = False
        self._lock = threading.Lock()
        self._refresh_posted = False
        self._tool_seq = 0
        self.reasoning = ""
        self.content = ""
        self.final_answer: Any = None
        self.tools: list[ToolView] = []
        # These are distinct views of usage. Context is the latest server-reported
        # request input, never an estimate of the next request.
        self.task_usage = ""
        self.context_tokens: int | None = None
        self.context_limit: int | None = None
        self.notices: list[str] = []
        # When the turn in progress started, on the monotonic clock. None between turns.
        self.turn_started: float | None = None
        # Tools before this one belong to earlier replies of the model.
        self._reply_tools = 0

    def attach(self, target: Any) -> None:
        if self._target is None:
            type(self)._attached += 1
        self._target = target
        self._closed = False

    def detach(self) -> None:
        if self._target is not None:
            type(self)._attached = max(0, type(self)._attached - 1)
        self._closed = True
        self._target = None

    @classmethod
    def is_active(cls) -> bool:
        return cls._attached > 0

    def _emit(self, message: Any) -> None:
        target = self._target
        if self._closed or target is None:
            return
        message.source = self
        try:
            target.post_message(message)
        except Exception:
            pass

    def _post_stream_refresh(self) -> None:
        with self._lock:
            if self._refresh_posted:
                return
            self._refresh_posted = True
        self._emit(StreamRefresh())

    def consume_stream(self) -> tuple[str, str]:
        with self._lock:
            self._refresh_posted = False
            return self.reasoning, self.content

    @property
    def closed(self) -> bool:
        return self._closed

    def on_rejoin(self, session: Any, view: dict[str, Any]) -> None:
        """Continue the text and tools of the turn in progress; the App draws them."""
        del session
        turn = view["active_turn"] or {}
        with self._lock:
            self.turn_started = _started_at(str(turn.get("started_at") or ""))
            self.reasoning = str(turn.get("reasoning") or "")
            self.content = str(turn.get("content") or "")
            self.tools = [
                tool_view(item) for item in turn.get("timeline") or [] if item.get("kind") == "tool"
            ]

    def on_user_message(self, text: str, *, queued: bool = False) -> None:
        del queued  # the transcript shows a waiting message like any other
        self._emit(UserMessage(text))

    def request_redraw(self) -> None:
        self._emit(SessionChanged())

    def on_waiting(self, reason: str) -> None:
        # The status line has it too, but may be too narrow for who is being waited for.
        self.on_system_notice(t("cli.once.waiting", reason=reason))

    def on_turn_started(self) -> None:
        self.turn_started = time.monotonic()

    def on_turn_ended(self, outcome: str) -> None:
        self.turn_started = None
        if outcome == "cancelled":
            self.on_system_notice(t("tui.stopped"))

    def running_tools(self) -> list[ToolView]:
        """The calls of the model's last reply that have not ended."""
        with self._lock:
            return [tool for tool in self.tools[self._reply_tools:] if tool.status not in {"done", "error"}]

    def on_turn_begin(self) -> None:
        with self._lock:
            self._reply_tools = len(self.tools)
            self.reasoning = ""
            self.content = ""
            self.final_answer = None
            self._refresh_posted = False
        self._emit(TurnBegin())

    def on_reasoning_delta(self, piece: str) -> None:
        if not piece:
            return
        with self._lock:
            self.reasoning += piece
        self._post_stream_refresh()

    def on_content_delta(self, piece: str) -> None:
        if not piece:
            return
        with self._lock:
            self.content += piece
        self._post_stream_refresh()

    def on_tool_call(self, tool_call: ToolCall | dict) -> None:
        freeze = ""
        with self._lock:
            freeze = self.content
            self.reasoning = ""
            self.content = ""
            self._refresh_posted = False
            self._tool_seq += 1
            key = tool_call_id(tool_call) or f"tool-{self._tool_seq}"
            view = ToolView(
                key=key,
                name=tool_call_name(tool_call),
                arguments=tool_call_args(tool_call),
            )
            self.tools.append(view)
        if freeze:
            self._emit(DraftFreeze(freeze))
        self._emit(ToolUpsert(view))

    def on_tool_phase(self, tool_call: ToolCall | dict, phase: str) -> None:
        call_id = tool_call_id(tool_call)
        with self._lock:
            view = next((item for item in self.tools if item.key == call_id), None)
            if view is None:
                return
            view.status = phase
        self._emit(ToolUpsert(view))

    def on_command_output(self, line: str) -> None:
        with self._lock:
            running = [
                block for block in self.tools
                if block.status == "running" and block.name == "shell"
            ]
            if not running:
                return
            block = running[-1]
            block.output += line
            view = block
        self._emit(ToolUpsert(view))

    def on_tool_result(
        self, tool_call: ToolCall | dict, tool_result: ToolResult | dict,
    ) -> None:
        if hasattr(tool_result, "to_dict"):
            tool_result = tool_result.to_dict()
        call_id = tool_call_id(tool_call)
        name = tool_call_name(tool_call)
        with self._lock:
            block = None
            if call_id:
                for item in self.tools:
                    if item.key == call_id:
                        block = item
                        break
            if block is None:
                running = [
                    item for item in self.tools
                    if item.status == "running" and item.name == name
                ]
                block = running[-1] if running else None
            if block is None:
                self._tool_seq += 1
                block = ToolView(
                    key=call_id or f"tool-{self._tool_seq}",
                    name=name,
                    arguments=tool_call_args(tool_call),
                    status="running",
                )
                self.tools.append(block)
            block.settle(tool_result)
            view = block
        self._emit(ToolUpsert(view))

    def on_final(self, answer: Any) -> None:
        text = stringify_answer(answer)
        with self._lock:
            self.final_answer = answer
            self.content = text
            self._refresh_posted = False
        self._emit(FinalAnswer(text))

    def on_completion_rejected(self, issues: Any = ()) -> None:
        detail = format_issues(issues)
        freeze = ""
        with self._lock:
            freeze = self.content
            self.reasoning = ""
            self.content = ""
            self._refresh_posted = False
        if freeze:
            self._emit(DraftFreeze(freeze))
        self.on_system_notice(t("verification.rejected", detail=detail))

    def on_usage(
        self,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        total_tokens: int | None,
        context_limit: int | None,
    ) -> None:
        with self._lock:
            self.context_tokens = prompt_tokens
            self.context_limit = context_limit
        self._emit(StatusChanged())

    def on_usage_summary(
        self, prompt_tokens: int, completion_tokens: int, total_tokens: int,
    ) -> None:
        with self._lock:
            self.task_usage = (
                f"task total  ·  {prompt_tokens:,} in  ·  "
                f"{completion_tokens:,} out  ·  {total_tokens:,} total"
            )
            detail = (
                "Task usage:\n"
                f"{prompt_tokens:,} in\n"
                f"{completion_tokens:,} out\n"
                f"{total_tokens:,} total"
            )
            started = self.turn_started
        self._emit(TaskUsage(usage_line(total_tokens, None if started is None else time.monotonic() - started), detail))

    def on_context_compact(
        self,
        folded_count: int,
        prompt_tokens: int | None,
        context_limit: int | None,
        context_watermark: float,
    ) -> None:
        if prompt_tokens is not None and context_limit:
            ctx = f"{prompt_tokens:,}/{context_limit:,}"
        else:
            ctx = "?/?"
        if folded_count > 0:
            msg = f"context compact: folded {folded_count} · {ctx}"
        else:
            msg = f"context compact: nothing to fold · {ctx}"
        self.on_system_notice(msg)

    def on_checkpoint_error(self, error: str) -> None:
        self.on_system_notice(t("notice.checkpoint_failed", detail=error))

    def on_agent_event(self, event: dict[str, Any]) -> None:
        status = str(event.get("status", "unknown"))
        task_id = str(event.get("task_id", "?"))
        depth = event.get("depth", "?")
        task = str(event.get("task", ""))
        if len(task) > 80:
            task = task[:77] + "…"
        line = f"agent {task_id[:8]} · d{depth} · {status}"
        if task:
            line += f"  {task}"
        if reason := agent_failure_text(event):
            line += f"\n  {reason}"
        with self._lock:
            self.notices.append(line)
        self._emit(AgentEventNotice(event, line))

    def on_system_notice(self, text: str | Text, *, code: str = "", params: dict | None = None) -> None:
        del code, params
        with self._lock:
            self.notices.append(str(text))
        self._emit(SystemNotice(text))
