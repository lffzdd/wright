"""Everything an interface can do with one open session, apart from drawing it.

HTTP routes use a ``SessionHandle`` directly. A terminal that runs a session
serves the same operations to other processes, so this does not depend on the
web package.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..application.composition.runtime import WrightRuntime, shutdown_runtime
from ..application.planning.projection import project_plan
from ..application.session.dispatch import process_session_event
from ..application.session.history_projection import project_history, seed_ids
from ..application.session.service import SessionService, SessionServiceError
from ..application.session_runtime.attachments import public_attachment
from ..application.session_runtime.tool_projection import tool_phase
from ..common.errors import coded, error_display
from ..core.logger import get_logger
from ..core.paths import project_id
from ..domain.model.attachment import AttachmentError, AttachmentRecord
from ..domain.model.tool import ArtifactRef
from ..domain.model.work import Work
from .typed_input import send_typed


def _tool_state(item: dict[str, Any]) -> dict[str, Any]:
    """Map a run tool record onto the frontend ToolState fields."""

    result = item.get("result") if isinstance(item.get("result"), dict) else {}
    tool: dict[str, Any] = {
        "call_id": item.get("call_id"),
        "name": item.get("name") or item.get("tool_name") or "tool",
        "phase": tool_phase(item.get("phase") or item.get("status") or "planned"),
    }
    if "arguments" in item:
        tool["arguments"] = item["arguments"]
    if result:
        if "ok" in result:
            tool["ok"] = result["ok"]
        if result.get("err"):
            tool["err"] = result["err"]
        if "data" in result:
            tool["data"] = result["data"]
        if result.get("artifacts"):
            tool["artifacts"] = [
                {key: value for key, value in artifact.items() if key != "storage_path"}
                if isinstance(artifact, dict) else artifact
                for artifact in result["artifacts"]
            ]
    return tool


logger = get_logger(__name__)


class RuntimeManagerError(RuntimeError):
    def __init__(self, message: str = "", *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def request_view(built: dict[str, Any], session: Any, *, raw: bool) -> dict[str, Any]:
    """An assembled request in the layout of the full-request view."""
    from ..application.workspace.context_usage import calibrate

    result = _whole(calibrate(built["report"], getattr(session, "context_history", ())), built["sent"])
    if raw:
        result["request"] = built["sent"].body(built["messages"], built["tools"])
    return result


def recorded_view(stored: dict[str, Any] | None) -> dict[str, Any]:
    """A logged request in the same layout, with what came back."""
    from ..application.workspace.context_usage import calibrate

    if stored is None:
        raise RuntimeManagerError("no such request, or it is no longer kept", status_code=404)
    report = stored["report"]
    usage = (stored.get("response") or {}).get("usage") or {}
    actual = usage.get("prompt_tokens")
    if isinstance(actual, int) and actual > 0 and isinstance(report.get("used"), int):
        # The provider counted this very request, so its count is the total.
        report = calibrate(report, [{"estimated": report["used"], "actual": actual}])
    return {
        **_whole(report, stored["sent"]),
        "request": stored["sent"].body(stored["messages"], stored["tools"]),
        "meta": stored.get("meta"),
        "response": stored.get("response"),
    }


def _whole(report: dict[str, Any], sent: Any) -> dict[str, Any]:
    from ..application.workspace.context_usage import context_detail

    return {
        **context_detail(report),
        "params": sent.params,
        "used": report.get("used"),
        "calibrated_used": report.get("calibrated_used"),
        "limit": report.get("limit"),
        "turns": report.get("turns", []),
    }


class SessionHandle:
    """Adapter over the shared session service.

    It transfers bytes and projects a snapshot. Attachment validation and
    session commands are delegated to ``SessionService``.
    """

    def __init__(self, runtime: WrightRuntime | None = None, *, opened: Any = None) -> None:
        if opened is not None:
            self.runtime = opened.runtime
            self.publisher = opened.publisher
            self.interactions = opened.interactions
            self.service = opened.service
        else:
            if runtime is None:
                raise RuntimeManagerError("session handle requires a runtime")
            self.runtime = runtime
            self.publisher = runtime.publisher
            self.interactions = runtime.interaction_broker
            self.service = SessionService(
                runtime,
                event_processor=process_session_event,
                shutdown=shutdown_runtime,
            )
            self.service.start()
        turn_ids, run_ids = seed_ids(self.runtime.session_state)

        def seed(_seq: int, _stream_id: str) -> None:
            self.publisher.display.seed(turn_ids, run_ids)

        self.publisher.capture(seed)

    @property
    def session_id(self) -> str:
        return self.runtime.session_state.session_id

    @property
    def closed(self) -> bool:
        return self.service.closed

    @property
    def thread(self):
        return self.service.runner.thread

    def _attachment_summaries(self, attachment_ids: list[str]) -> list[dict[str, object]]:
        if not attachment_ids:
            return []
        try:
            return [
                public_attachment(record)
                for record in self.runtime.session_state.attachment_records(attachment_ids)
            ]
        except (AttributeError, ValueError) as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def upload_attachment(self, filename: str, data: bytes) -> dict[str, object]:
        try:
            return self.service.add_attachment(self.session_id, filename, data)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def remove_attachment(self, attachment_id: str) -> None:
        try:
            self.service.remove_attachment(self.session_id, attachment_id)
        except SessionServiceError as exc:
            status = 404 if "not found" in str(exc) else 409
            raise RuntimeManagerError(str(exc), status_code=status) from exc

    def attachment_path(self, attachment_id: str) -> tuple[AttachmentRecord, Path]:
        record = self.runtime.session_state.attachments.get(attachment_id)
        if record is None:
            raise RuntimeManagerError("attachment not found", status_code=404)
        try:
            return record, self.runtime.attachment_store.path_for(record)
        except AttachmentError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def attachment_thumbnail_path(self, attachment_id: str) -> tuple[AttachmentRecord, Path]:
        record = self.runtime.session_state.attachments.get(attachment_id)
        if record is None:
            raise RuntimeManagerError("attachment not found", status_code=404)
        try:
            return record, self.runtime.attachment_store.thumbnail_path_for(record)
        except AttachmentError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def artifact_path(self, artifact_id: str) -> tuple[ArtifactRef, Path]:
        """Resolve only references recorded in this Session's tool history."""
        ref = self.runtime.session_state.artifact(artifact_id)
        if ref is None:
            raise RuntimeManagerError("artifact not found in this session", status_code=404)
        try:
            return ref, self.runtime.artifact_store.path_for(ref)
        except (FileNotFoundError, ValueError) as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def submit(
        self, prompt: str, command_id: str, attachment_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        references: list[dict[str, Any]] | None = None,
        quotes: list[dict[str, Any]] | None = None,
        *, blocks_added: bool = False,
    ) -> dict[str, Any]:
        if not command_id:
            raise RuntimeManagerError("command_id is required")
        try:
            if blocks_added:
                return self.service.submit(prompt, command_id, references=[], blocks_added=True)
            return send_typed(
                self.service, prompt, command_id,
                attachment_ids=attachment_ids, document_ids=document_ids, references=references, quotes=quotes,
            )
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def start_plan(self, prompt: str, command_id: str, permission_mode: str | None = None) -> dict[str, Any]:
        """Leave Plan mode and carry out the plan written there."""
        try:
            return self.service.start_plan(prompt, command_id, permission_mode=permission_mode)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def change_goal(self, action: str) -> dict[str, Any]:
        """Pause, resume or clear what the session works toward."""
        try:
            return self.service.change_goal(action)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def rewind_files(self, message_id: str) -> dict[str, Any]:
        """What restoring files along with a rewind to ``message_id`` would do."""
        try:
            return self.service.rewind_files(message_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def rewind(
        self, message_id: str, command_id: str, prompt: str | None = None, files_revision: str | None = None,
    ) -> dict[str, Any]:
        """Drop the turn started by ``message_id`` and what followed, then resend it."""
        if not command_id:
            raise RuntimeManagerError("command_id is required")
        try:
            return self.service.rewind(message_id, command_id, prompt, files_revision=files_revision)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def cancel(self, command_id: str) -> dict[str, Any]:
        """Stop the current turn and leave queued messages in place."""

        if not command_id:
            raise RuntimeManagerError("command_id is required")
        try:
            return self.service.stop_current(command_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def cancel_all(self, command_id: str) -> dict[str, Any]:
        """Stop the current turn and cancel every queued message."""

        if not command_id:
            raise RuntimeManagerError("command_id is required")
        try:
            return self.service.stop_all(command_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def cancel_queued(self, command_id: str, target_command_id: str) -> dict[str, Any]:
        try:
            return self.service.cancel_queued(command_id, target_command_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def respond(self, command_id: str, request_id: str, answer: Any) -> dict[str, Any]:
        try:
            return self.service.respond_interaction(command_id, request_id, answer)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def command_status(self, command_id: str) -> dict[str, Any]:
        try:
            return self.service.command_status(command_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def subagent_timeline(self, task_id: str) -> dict[str, Any]:
        try:
            return self.service.subagent_timeline(task_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def cancel_subagent(self, task_id: str) -> dict[str, Any]:
        try:
            return self.service.cancel_subagent(task_id)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def message_subagent(self, task_id: str, text: str) -> dict[str, Any]:
        return self._on_subagent(self.service.message_subagent, task_id, text)

    def merge_subagent(self, task_id: str, mark_conflicts: bool = False) -> dict[str, Any]:
        return self._on_subagent(self.service.merge_subagent, task_id, mark_conflicts=mark_conflicts)

    @staticmethod
    def _on_subagent(action: Callable[..., dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return action(*args, **kwargs)
        except SessionServiceError as exc:
            code, params = error_display(exc)
            error = RuntimeManagerError(str(exc), status_code=409)
            raise (coded(error, code, **params) if code else error) from exc

    def stop_background(self, task_id: str) -> dict[str, Any]:
        return self.service.stop_background(task_id)

    def snapshot(self, *, transcript: bool = True) -> dict[str, Any]:
        """Project the view at one sequence watermark.

        ``transcript=False`` leaves out ``history``, ``timeline`` and the running
        turn: a page that follows the event stream has them, and only refreshes
        the panels beside them.

        ``capture`` holds the publisher lock only while copying state. The
        returned ``last_seq`` is that watermark, not a later read.
        """

        def build(seq: int, stream_id: str) -> dict[str, Any]:
            state = self.runtime.session_state
            service_snapshot = self.service.snapshot()
            view = self.publisher.display.view()
            # The transcript is delivered once, in timeline; active_turn only
            # carries the streaming cursor and execution metadata.
            active = (
                {key: value for key, value in view["active_turn"].items()
                 if key not in {"timeline", "message_index"}}
                if view["active_turn"] is not None else None
            )
            authoritative_run = service_snapshot["active_run"]
            if active is None and authoritative_run is not None:
                active = {
                    "run_id": authoritative_run["run_id"],
                    "turn_id": None,
                    "prompt": authoritative_run["goal"],
                    "attachments": self._latest_user_attachments(),
                    "reasoning": "",
                    "content": "",
                    "tools": [
                        _tool_state(item) for item in authoritative_run["tools"]
                    ],
                }
            elif active is not None and not active.get("tools") and authoritative_run is not None:
                active = {
                    **active,
                    "tools": [_tool_state(item) for item in authoritative_run["tools"]],
                }
            usage = state.task_usage()
            request = view["request_usage"]
            from ..application.workspace.timeline import (
                project_accessed_files,
                project_subagents,
                project_timeline,
            )

            breakdown = self.service.context_breakdown()
            idle = getattr(self.runtime, "agent_idle", None)
            queued_commands = [
                {
                    "command_id": item["command_id"],
                    "prompt": item["prompt"],
                    **({"attachments": item["attachments"]} if item.get("attachments") else {}),
                    **({"quotes": item["quotes"]} if item.get("quotes") else {}),
                }
                for item in service_snapshot["queued_commands"]
            ]
            conversation = {
                "history": project_history(
                    state,
                    set(self.publisher.display.published_turns),
                    set(self.publisher.display.published_runs),
                ),
                "active_turn": active,
                "timeline": project_timeline(
                    state, service_snapshot["pending_interactions"], live_turn=view["active_turn"],
                    live_command=view["user_command"],
                    stopped=view["active_turn"] is None and idle is not None and idle.is_set(),
                ),
            } if transcript else {}
            return {
                "stream_id": stream_id,
                "last_seq": seq,
                "session": self.summary(),
                **conversation,
                "agents": view["agents"],
                "plan": project_plan(
                    state.plan_manager.snapshot(), service_snapshot["pending_interactions"],
                    owner_task_id=state.agent_task_id or "", owner_session_id=state.session_id,
                ),
                "pending_interactions": service_snapshot["pending_interactions"],
                "notices": view["notices"],
                "queued_commands": queued_commands,
                "queue_depth": len(queued_commands),
                "usage": {
                    "kind": "provider_billing",
                    "prompt_tokens": usage.prompt_tokens,
                    "completion_tokens": usage.completion_tokens,
                    "total_tokens": usage.total_tokens,
                    "cache_read_tokens": usage.cache_read_tokens,
                    "cache_write_tokens": usage.cache_write_tokens,
                    "reasoning_tokens": usage.reasoning_tokens,
                    # Unknown, not zero, while any request had no known price.
                    "cost_usd": round(usage.cost_usd, 6) if usage.cost_known else None,
                    "request_prompt_tokens": None if request is None else request.get("prompt_tokens"),
                    "request_completion_tokens": None if request is None else request.get("completion_tokens"),
                    "request_total_tokens": None if request is None else request.get("total_tokens"),
                    "context_tokens": (
                        view["context_tokens"]
                        if view["context_tokens"] is not None
                        else getattr(state, "request_context_tokens", None)
                    ),
                    "context_limit": (
                        view["context_limit"]
                        if view["context_limit"] is not None
                        else self.runtime.llm.context_limit
                    ),
                },
                "context_breakdown": breakdown,
                "subagents": project_subagents(state),
                "background_tasks": self.service.background_tasks(),
                "accessed_files": project_accessed_files(state),
                "mcp_servers": self.service.mcp_servers(),
                "project_hooks": self.service.project_hooks(),
            }

        return self.service.capture(build)

    def _latest_user_attachments(self) -> list[dict[str, Any]]:
        records = getattr(self.runtime.session_state, "message_records", None)
        if not isinstance(records, list):
            return []
        for record in reversed(records):
            if getattr(record, "source", "") != "user_input":
                continue
            message = record.message
            if message.get("role") != "user":
                continue
            attachment_ids = message.get("attachments") or []
            if isinstance(attachment_ids, list) and attachment_ids:
                return self._attachment_summaries([str(item) for item in attachment_ids])
        return []

    def context_detail(self, *, category: str | None = None, turn: int | None = None) -> dict[str, Any]:
        """Every item of one Context category or turn, with its full content.

        It is assembled for the next request on demand, so the snapshot stays
        small. Unknown categories and turns raise ``KeyError``.
        """
        from ..application.workspace.context_usage import context_detail

        agent = getattr(self.runtime, "agent", None)
        preview = getattr(agent, "preview_context", None)
        if not callable(preview):
            raise RuntimeManagerError("context detail is unavailable", status_code=409)
        return context_detail(preview(detail=True), category=category, turn=turn)

    def context_request(self, *, raw: bool = False) -> dict[str, Any]:
        """The next request whole and in order, for the full-request view.

        The total is anchored on the last provider count, the same number the
        Context tab shows. ``raw`` adds the messages and tools as they go on
        the wire, for copying.
        """
        agent = getattr(self.runtime, "agent", None)
        build = getattr(agent, "request_context", None)
        if not callable(build):
            raise RuntimeManagerError("context detail is unavailable", status_code=409)
        return request_view(build(), getattr(self.runtime, "session_state", None), raw=raw)

    def turn_requests(self, ordinal: int) -> dict[str, Any]:
        """The logged model requests of one user turn, oldest first."""
        from ..application.workspace.timeline import turn_request_ids

        state = getattr(self.runtime, "session_state", None)
        return {"requests": turn_request_ids(state, ordinal) if state is not None else []}

    def recorded_request(self, request_id: str) -> dict[str, Any]:
        """One logged request in the full-request layout, with what came back."""
        agent = getattr(self.runtime, "agent", None)
        read = getattr(agent, "recorded_request", None)
        return recorded_view(read(request_id) if callable(read) else None)

    def summary(self) -> dict[str, Any]:
        summary = self.service.summary()
        return {
            **summary,
            "project_id": project_id(Path(summary["project_root"])),
            "recoverable": True,
        }

    def set_model(self, model: str) -> dict[str, Any]:
        try:
            self.service.set_model(model)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc
        return self.summary()

    def set_effort(self, effort: str) -> dict[str, Any]:
        try:
            self.service.set_effort(effort)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc
        return self.summary()

    def blocks(self) -> dict[str, Any]:
        try:
            return self.service.blocks()
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def set_blocks(self, chosen: list[str] | None, works: list[str] | None = None) -> dict[str, Any]:
        try:
            return self.service.set_blocks(chosen, works)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def set_work(self, work: str | Work) -> dict[str, Any]:
        try:
            self.service.set_work(work)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc
        return self.summary()

    def set_mcp_server(self, name: str, enabled: bool) -> list[dict[str, Any]]:
        try:
            return self.service.set_mcp_server(name, enabled)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def reconnect_mcp_server(self, name: str) -> list[dict[str, Any]]:
        try:
            return self.service.reconnect_mcp_server(name)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def trust_mcp_server(self, name: str, approved: bool) -> list[dict[str, Any]]:
        try:
            return self.service.trust_mcp_server(name, approved)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def trust_project_hooks(self, approved: bool) -> dict[str, Any]:
        try:
            return self.service.trust_project_hooks(approved)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def skills(self) -> list[dict[str, Any]]:
        return self.service.skills()

    def set_skill(self, skill_id: str, enabled: bool) -> list[dict[str, Any]]:
        try:
            return self.service.set_skill(skill_id, enabled)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc)) from exc

    def set_execution_policy(
        self,
        *,
        interaction_mode: str | None = None,
        permission_mode: str | None = None,
        execution_mode: str | None = None,
    ) -> dict[str, Any]:
        try:
            return self.service.set_execution_policy(
                interaction_mode=interaction_mode,
                permission_mode=permission_mode,
                execution_mode=execution_mode,
            )
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def upload_document(self, filename: str, data: bytes) -> dict[str, Any]:
        try:
            return self.service.add_document(self.session_id, filename, data)
        except SessionServiceError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def close(self) -> bool:
        return self.service.close(wait_timeout=5)


def session_handle(opened: Any) -> SessionHandle:
    """The one handle of a session that runs in this process."""
    handle = getattr(opened, "handle", None)
    if handle is None:
        handle = opened.handle = SessionHandle(opened=opened)
    return handle


__all__ = ["RuntimeManagerError", "SessionHandle", "session_handle"]
