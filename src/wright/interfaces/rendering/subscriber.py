"""Project serializable UI events onto a Renderer.

This module does not create the application event channel. Hosts subscribe
after the application has opened one.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from ...application.session.history_projection import command_result
from ...application.session_runtime.events import (
    UiEventEnvelope,
    model_turn_started,
    notice_display,
)
from ...application.workspace.references import shown_words
from ...core.logger import get_logger
from ...domain.model.tool import ToolCall, ToolResult
from ..i18n import failure_text, format_issues, present, queue_text, t
from .activity import wake_text
from .agents import AgentProgress
from .contracts import TURN_FAILED, Renderer, is_own_command
from .goal import goal_change
from .tool import call_line

logger = get_logger(__name__)


class RendererEventSubscriber:
    """Project serializable UI events back into an existing terminal renderer.

    Root events update the main transcript. Child events stay out of that
    transcript and become delegation progress lines.
    """

    receives_notices = True

    def __init__(
        self,
        renderer: Renderer,
        *,
        session_provider: Callable[[], Any] | None = None,
    ) -> None:
        self.renderer = renderer
        self._calls: dict[str, ToolCall] = {}
        self._agents = AgentProgress()
        self._session_provider = session_provider
        self._gate = threading.RLock()
        self._stopped = False
        self._goal: tuple[str, str, str] | None = None

    def stop(self) -> None:
        """Show nothing more. An event being drawn is finished first."""
        with self._gate:
            self._stopped = True

    def __call__(self, event: UiEventEnvelope) -> None:
        with self._gate:
            if self._stopped:
                return
            try:
                self._project(event)
            except OSError:
                # A window that was closed takes nothing any more. That must not end the turn it showed.
                logger.debug("an event could not be drawn", exc_info=True)

    def _project(self, event: UiEventEnvelope) -> None:
        payload = event.payload
        if (notifier := getattr(self.renderer, "notifier", None)) is not None:
            notifier(event)
        if _agent_depth(payload) > 0:
            self._project_child(event)
            return
        if event.type == "session.history_requested":
            self._render_history(payload)
            return
        if event.type == "turn.started":
            self.renderer.on_turn_started()
            if isinstance(wake := payload.get("wake"), dict):
                self.renderer.on_system_notice(wake_text(wake))
        elif event.type in {"turn.completed", "turn.failed", "turn.cancelled"}:
            if event.type != "turn.completed":
                # What was being written gets no end of its own. Settle it before saying why.
                self.renderer.on_turn_begin()
            self.renderer.on_turn_ended(event.type.removeprefix("turn."))
        if event.type == "session.goal_updated":
            self._project_goal(payload.get("goal"))
            return
        if event.type == "command.accepted":
            self._project_command(payload)
            return
        if event.type.startswith("user_command."):
            self._project_user_command(event.type, payload)
        elif event.type == "reasoning.delta":
            self.renderer.on_reasoning_delta(str(payload.get("piece", "")))
        elif event.type == "content.delta":
            self.renderer.on_content_delta(str(payload.get("piece", "")))
        elif event.type == "content.final":
            self.renderer.on_final(payload.get("content"))
        elif event.type in {"tool.planned", "tool.awaiting_approval", "tool.running"}:
            call = ToolCall(
                name=str(payload.get("name", "tool")),
                arguments=dict(payload.get("arguments") or {}),
                id=str(payload.get("call_id", "")),
            )
            self._calls[call.id] = call
            if event.type == "tool.planned":
                self.renderer.on_tool_call(call)
            else:
                self.renderer.on_tool_phase(call, event.type.removeprefix("tool."))
        elif event.type == "tool.output":
            self.renderer.on_tool_output(
                str(payload.get("call_id", "")),
                str(payload.get("output", "")),
            )
        elif event.type == "tool.finished":
            call_id = str(payload.get("call_id", ""))
            call = self._calls.get(call_id) or ToolCall(
                name=str(payload.get("name", "tool")), arguments={}, id=call_id
            )
            result = ToolResult(
                ok=bool(payload.get("ok")),
                err=str(payload.get("err", "")),
                data=payload.get("data"),
                display=payload.get("display"),
            )
            self.renderer.on_tool_result(call, result)
            self._show_review(payload)
        elif event.type == "usage.request":
            self.renderer.on_usage(
                payload.get("prompt_tokens"), payload.get("completion_tokens"),
                payload.get("total_tokens"), payload.get("context_limit"),
            )
        elif event.type == "usage.task":
            self.renderer.on_usage_summary(
                int(payload.get("prompt_tokens", 0)),
                int(payload.get("completion_tokens", 0)),
                int(payload.get("total_tokens", 0)),
            )
        elif event.type == "system.notice":
            kind = payload.get("kind")
            if kind == "commitment_due":
                self.renderer.on_system_notice(_notice_text(payload), code="commitment_due")
            elif kind == "completion_rejected":
                self.renderer.on_completion_rejected(payload.get("issues", ()))
            elif kind == "context_compact":
                self.renderer.on_context_compact(
                    int(payload.get("folded_count", 0)),
                    payload.get("prompt_tokens"),
                    payload.get("context_limit"),
                    float(payload.get("context_watermark", 0)),
                )
            else:
                self.renderer.on_system_notice(_notice_text(payload), code=str(payload.get("code") or ""))
        elif event.type == "turn.failed" and payload.get("error"):
            code, params = notice_display(event.type, payload)
            detail = failure_text(code if payload.get("code") else "", params, fallback=str(payload.get("error")))
            self.renderer.on_system_notice(t("notice.turn_failed", detail=detail), code=TURN_FAILED)
        elif event.type == "turn.completed" and payload.get("plan_ready"):
            self.renderer.on_system_notice(t("plan.ready"))
        elif event.type == "system.checkpoint_error":
            self.renderer.on_checkpoint_error(str(payload.get("error", "")))
        elif event.type == "task.updated":
            if not self._agents.merged(payload):
                self.renderer.on_agent_event(self._agents.reported(payload))
        elif event.type == "session.status_changed":
            if model_turn_started(payload):
                self.renderer.on_turn_begin()
            elif payload.get("execution") == "queued" and (reason := queue_text(payload)):
                self.renderer.on_waiting(reason)
        elif event.type == "turn.interjected":
            # The terminal already echoed the text when it was typed.
            preview = " ".join(str(payload.get("prompt", "")).split())
            if len(preview) > 80:
                preview = preview[:77] + "..."
            self.renderer.on_system_notice(t("cli.interjected_preview", preview=preview))

    def _project_user_command(self, event_type: str, payload: dict[str, Any]) -> None:
        """The person's own command, drawn as a shell call."""
        identity = str(payload.get("id") or "")
        if event_type == "user_command.output":
            self.renderer.on_tool_output(identity, str(payload.get("piece") or ""))
            return
        call = ToolCall(name="shell", arguments={"command": str(payload.get("command") or "")}, id=identity)
        if event_type == "user_command.started":
            self.renderer.on_tool_call(call)
            self.renderer.on_tool_phase(call, "running")
            return
        entry = command_result(payload)
        self.renderer.on_tool_result(call, ToolResult(ok=entry["ok"], err=entry["err"], data=entry["data"]))

    def _project_goal(self, goal: Any) -> None:
        """Say once how the goal stands when that changes. Its turns speak for themselves."""
        stands = (goal["id"], goal["status"], goal["code"]) if isinstance(goal, dict) else None
        before, self._goal = self._goal, stands
        if stands == before:
            return
        if stands is None:
            self.renderer.on_system_notice(t("notice.goal.cleared"))
        elif goal["status"] != "active":
            self.renderer.on_system_notice(goal_change(goal))

    def _project_command(self, payload: dict[str, Any]) -> None:
        """What was typed here is on screen already; show what came from another window."""
        if payload.get("duplicate") or is_own_command(str(payload.get("command_id") or "")):
            return
        command = payload.get("command")
        if command == "turn.submit":
            names = ", ".join(str(item.get("filename") or "image") for item in payload.get("attachments") or [])
            text = "\n".join(part for part in (shown_words(str(payload.get("prompt") or ""), payload.get("quotes") or ()), f"🖼 {names}" if names else "") if part)
            self.renderer.on_user_message(text, queued=bool(payload.get("queued")))
        elif command in {"turn.cancel", "turn.cancel_all"}:
            self.renderer.on_system_notice(t("session.stopped_elsewhere"))

    def _show_review(self, payload: dict[str, Any], prefix: str = "") -> None:
        """Say why ``auto`` let a call run. A blocked one says so in its error."""
        audit = payload.get("permission_audit")
        review = audit.get("review") if isinstance(audit, dict) else None
        if isinstance(review, dict) and review.get("decision") == "allow":
            self.renderer.on_system_notice(prefix + present(str(review.get("code")), review.get("params") or {}, fallback=""))

    def _project_child(self, event: UiEventEnvelope) -> None:
        payload = event.payload
        depth = _agent_depth(payload)
        prefix = "    " * (depth - 1) + "│ "
        if event.type == "tool.planned":
            entry = self._agents.calls(
                str(payload.get("agent_task_id") or ""),
                call_line(str(payload.get("name", "tool")), payload.get("arguments"), width=48),
            )
            if entry is not None:
                self.renderer.on_agent_event(entry)
        elif event.type == "tool.finished":
            self._show_review(payload, prefix)
        elif event.type == "system.notice" and payload.get("kind") == "completion_rejected":
            self.renderer.on_system_notice(
                t("agent.child.verification", prefix=prefix, detail=format_issues(payload.get("issues")))
            )
        elif event.type == "task.updated":
            if not self._agents.merged(payload):
                self.renderer.on_agent_event(self._agents.reported(payload))

    def _render_history(self, payload: dict[str, Any]) -> None:
        render = getattr(self.renderer, "render_session_history", None)
        session = self._session_provider() if self._session_provider is not None else None
        if hasattr(session, "history_items"):
            return  # asked for where the session runs; a window that joined it draws its own
        if not callable(render) or session is None:
            self.renderer.on_system_notice(t("history.above"))
            return
        max_turns = payload.get("max_turns", 5)
        pager = bool(payload.get("pager"))
        if pager:
            render(session, pager=True)
            return
        render(session, max_turns=int(max_turns) if isinstance(max_turns, int) else 5)


def _notice_text(payload: dict[str, Any]) -> str:
    text = str(payload.get("text") or "")
    code = payload.get("code")
    params = payload.get("params")
    if isinstance(code, str) and code:
        return present(code, params if isinstance(params, dict) else {}, fallback=text)
    return text


def _agent_depth(payload: dict[str, Any]) -> int:
    value = payload.get("agent_depth", 0)
    return value if isinstance(value, int) and value > 0 else 0
