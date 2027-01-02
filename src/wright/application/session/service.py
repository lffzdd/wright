"""UI-independent session commands.

``SessionService`` owns user-command de-duplication, queued input
cancellation, interaction resolution and model persistence. The worker thread
lives in ``runner`` and only consumes the existing runtime event protocol.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from ...common.errors import coded
from ...core.git import head_branch
from ...core.logger import get_logger
from ...domain.model.agent.control import (
    TERMINAL_AGENT_TASK_STATUSES,
    AgentControlError,
    AgentTaskRecord,
)
from ...domain.model.attachment import AttachmentError
from ...domain.model.blocks import BLOCK_IDS, PRESETS, RETIRED, expand
from ...domain.model.command import STOPPED_BY_USER
from ...domain.model.llm.model_adapters import available_models, has_responses_state
from ...domain.model.llm.model_names import effort_levels_by_name, nearest_effort
from ...domain.model.mcp import MCP_TOOL_PREFIX, mcp_prompt_arguments, mcp_prompt_usage
from ...domain.model.session import INTERACTIVE_SESSION_LABEL, HistoryRewriteError
from ...domain.model.session.block_marks import BLOCKS_KEY
from ...domain.model.session.conversation import USER_INPUT_SOURCE
from ...domain.model.session.goal import GoalError
from ...domain.model.session.quotes import clean_quotes, shown_quote
from ...domain.model.session.run import TERMINAL_RUN_STATUSES
from ...domain.model.session.side import is_side_session
from ...domain.model.session.user_command import USER_COMMAND_PREFIX
from ...domain.model.session.user_text import request_title
from ...domain.model.settings import REASONING_EFFORTS, SettingsError
from ...domain.model.skills import SkillNotFoundError
from ...domain.model.work import DEFAULT_WORK, Work, WorkError, draft_snapshot
from ...domain.model.workspace.worktree import WorktreeError
from ...domain.policy.permission.resolver import sandbox_network_granted
from ..agent.child_merge import merge_child
from ..agent.child_run import task_event
from ..execution.directory import wait_fields
from ..session_runtime.errors import SessionClosedError, SessionServiceError
from ..session_runtime.events import session_status
from ..workspace.change_lock import ChangeBusyError, change_operation
from ..workspace.context_usage import (
    calibrate,
    context_used,
    empty_context,
    last_recalled,
)
from ..workspace.journal import ChangeJournalError, SessionChangeJournal
from ..workspace.mcp_servers import project_mcp_servers
from ..workspace.mentions import capture_turn, find_mentions, without_notes
from ..workspace.modes import ceiling_for
from ..workspace.references import (
    attached_part,
    shown_words,
    split_captures,
)
from ..workspace.session_commands import close_path, open_path, opened_paths
from ..workspace.timeline import project_subagent_timeline
from .goals import clear_goal, goal_view, pause_goal, restore_goal, resume_goal
from .history_projection import project_history, seed_ids
from .notices import EndedMeanwhile
from .runner import RuntimeShutdown, SessionRunner
from .side import drop_responses_state
from .title import first_user_request, generate_title, is_unlabeled

# How much can be said to a subagent at once, as much as the agent itself may say.
MAX_AGENT_MESSAGE = 4_000

logger = get_logger(__name__)


def _last_assistant_text(session_state: Any) -> str:
    """Text of the latest assistant message, for naming the session."""
    try:
        messages = session_state.wire_messages()
    except (AttributeError, TypeError):
        return ""
    for message in reversed(messages):
        if message.get("role") == "assistant" and isinstance(message.get("content"), str) and message["content"].strip():
            return message["content"]
    return ""


def plan_steps(session_state: Any) -> list[dict[str, str]]:
    steps = getattr(getattr(session_state, "plan_manager", None), "steps", ())
    return [{"title": step.title, "status": step.status} for step in steps]


def plan_brief(session_state: Any) -> dict[str, Any] | None:
    """How far the plan is: steps done, steps in all, and the title of the current one."""
    steps = getattr(getattr(session_state, "plan_manager", None), "steps", ())
    if not steps:
        return None
    current = next((step.title for step in steps if step.status == "in_progress"), "")
    done = sum(1 for step in steps if step.status in {"completed", "skipped"})
    return {"done": done, "total": len(steps), "current": current}

if TYPE_CHECKING:
    from ..composition.runtime import WrightRuntime


EventProcessor = Callable[["WrightRuntime", str, object], bool]


def set_session_model(runtime: WrightRuntime, model: str) -> tuple[str, str]:
    """Mutate and persist model configuration, rolling back on save failure."""
    if not runtime.agent_idle.is_set():
        raise SessionServiceError("cannot change model while turn is running")
    cleaned = model.strip()
    if not cleaned:
        raise SessionServiceError("model name cannot be empty")
    current = str(runtime.llm.model)
    agent_llm = getattr(runtime.agent, "llm", None)
    previous_session_model = runtime.session_state.model_name
    if cleaned == current:
        return current, cleaned
    previous_transport = getattr(runtime.session_state, "llm_transport", None)
    retarget = getattr(runtime.llm, "retarget", None)
    if callable(retarget):
        # A model of another provider moves the client to that provider.
        try:
            undo_retarget = retarget(cleaned)
        except ValueError as exc:
            raise SessionServiceError(str(exc)) from exc
        transport = getattr(runtime.llm, "transport_name", None)
        if transport != "responses" and is_side_session(runtime.session_state.session_id):
            drop_responses_state(runtime.session_state)
        if transport != "responses" and has_responses_state(
            record.message for record in getattr(runtime.session_state, "message_records", ())
        ):
            undo_retarget()
            raise SessionServiceError(
                f"{cleaned} cannot continue this conversation: its history uses the Responses API; "
                "start a new session for this model"
            )
        runtime.session_state.llm_transport = transport
    else:
        runtime.llm.model = cleaned

        def undo_retarget() -> None:
            runtime.llm.model = current
    if agent_llm is not None and agent_llm is not runtime.llm:
        agent_llm.model = cleaned
    runtime.session_state.model_name = cleaned
    store = getattr(runtime.agent, "checkpoint_store", None)
    if store is not None:
        try:
            store.save(runtime.session_state)
        except Exception as exc:
            undo_retarget()
            if agent_llm is not None and agent_llm is not runtime.llm:
                agent_llm.model = current
            runtime.session_state.model_name = previous_session_model
            if callable(retarget):
                runtime.session_state.llm_transport = previous_transport
            raise SessionServiceError(f"checkpoint failed: {exc}") from exc
    publisher = getattr(runtime, "publisher", None)
    if publisher is not None:
        publisher.publish(
            "session.status_changed",
            session_status(runtime.session_state.session_id, model=cleaned),
        )
        return current, cleaned


def set_session_effort(runtime: WrightRuntime, effort: str) -> str:
    """Use this reasoning effort for the rest of the conversation; it is saved with it."""
    if not runtime.agent_idle.is_set():
        raise SessionServiceError("cannot change reasoning effort while turn is running")
    cleaned = effort.strip().lower()
    if cleaned not in REASONING_EFFORTS:
        raise SessionServiceError(f"reasoning effort must be one of: {', '.join(REASONING_EFFORTS)}")
    state = runtime.session_state
    previous, state.reasoning_effort = getattr(state, "reasoning_effort", None), cleaned
    store = getattr(runtime.agent, "checkpoint_store", None)
    if store is not None:
        try:
            store.save(state)
        except Exception as exc:
            state.reasoning_effort = previous
            raise SessionServiceError(f"checkpoint failed: {exc}") from exc
    for owner in (runtime.llm, getattr(runtime.agent, "llm", None)):
        for client in (owner, getattr(owner, "plan_client", None), getattr(owner, "fallback_client", None)):
            if client is not None:
                client.reasoning_effort = cleaned
    publisher = getattr(runtime, "publisher", None)
    if publisher is not None:
        shown = effort_view(runtime.llm, state.model_name)["reasoning_effort"]
        publisher.publish("session.status_changed", session_status(state.session_id, reasoning_effort=shown))
    return cleaned


def effort_view(llm: Any, model: str | None) -> dict[str, Any]:
    """The reasoning effort in use, the levels the model takes, and the one it uses by default."""
    levels = getattr(llm, "effort_levels", None)
    if levels is None:
        levels = () if getattr(llm, "transport_name", None) == "messages" else effort_levels_by_name(model or "")
    chosen = str(getattr(llm, "reasoning_effort", "") or "default")
    return {
        "reasoning_effort": nearest_effort(chosen, levels) if levels else chosen,
        "takes_effort": bool(levels),
        "effort_levels": list(levels),
        "default_effort": str(getattr(llm, "default_effort", "") or ""),
    }


def _queue_flags(payload: dict[str, Any]) -> dict[str, bool]:
    return {name: True for name in ("own_turn", "shell", "blocks_added") if payload.get(name)}


# As many as the list of conversations has.
_NAMED_SESSIONS = 100


def _quoted(quotes: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {"quotes": quotes} if quotes else {}


def _joins_a_turn(item: dict[str, Any]) -> bool:
    """Plain text can join the running turn; anything else starts its own."""
    prompt = str(item.get("prompt") or "").strip()
    said = bool(prompt or item.get("quotes"))
    return said and not prompt.startswith("/") and not item.get("attachments") and not item.get("own_turn")


class SessionService:
    """Common application service used by CLI, TUI and Web adapters."""

    def __init__(
        self,
        runtime: WrightRuntime,
        *,
        event_processor: EventProcessor | None = None,
        shutdown: RuntimeShutdown | None = None,
    ) -> None:
        if event_processor is None:
            from .dispatch import process_session_event

            event_processor = process_session_event
        if shutdown is None:
            from ..composition.runtime import shutdown_runtime

            shutdown = shutdown_runtime
        self.runtime = runtime
        self._event_processor = event_processor
        self.publisher = runtime.publisher
        permissions = getattr(runtime, "permissions", None)
        if permissions is not None and permissions.policy_updated is None:
            permissions.policy_updated = lambda owner_id, payload: self.publisher.publish("session.policy_updated", payload)
        manager = getattr(runtime, "mcp_manager", None)
        if manager is not None:
            # Servers connect late, drop out and come back on their own.
            manager.on_change = lambda: self.publisher.publish("session.mcp_updated", {"mcp_servers": self.mcp_servers()})
        self.interactions = runtime.interaction_broker
        self._lock = threading.RLock()
        # Commands of the repository that would have made a new worktree ready, had somebody approved them.
        self.unapproved_setup: list[str] = []
        # Ephemeral sessions need the same duplicate control replies as the ledger.
        self._commands: OrderedDict[str, str] = OrderedDict()
        self._queued: dict[str, dict[str, Any]] = {}
        self._unclaimed = ""  # a queued message the running turn could not take
        # Short numbers people type to pick a queued message. Never given out twice,
        # so a number cannot come to mean a later message.
        self._queue_numbers = itertools.count(1)
        self.last_activity = time.monotonic()
        self._cancelled: set[str] = set()
        # Messages left to the process that continues this session.
        self._handed_over: set[str] = set()
        # Other processes that follow this session now. The session directory sets it.
        self.callers: Callable[[], list[Any]] = list
        # Queued messages handed to the running turn. Their USER_INPUT events
        # are still in the queue and must not start a turn of their own.
        self._absorbed: set[str] = set()
        self._interjected: dict[str, dict[str, Any]] = {}
        self._active_command: str | None = None
        # The message being taken up, until its run begins; it may wait for the directory.
        self._starting: dict[str, Any] | None = None
        # Turns and runs on record before the message being worked on.
        self._settled: tuple[set[str], set[str]] = (set(), set())
        self._active_attachment_ids: set[str] = set()
        self._staged_references: list[dict[str, Any]] = []
        self._title_attempted = False
        # A new process receives a unique consumer id.  SQLite is the arbiter;
        # this value only identifies the winner of a claim, never grants a
        # second right to execute work.
        self._consumer_id = f"session-worker:{uuid4().hex}"
        agent = getattr(runtime, "agent", None)
        existing_run_started = getattr(agent, "on_run_started", None)

        def persist_run_id(run_id: str) -> None:
            if callable(existing_run_started):
                existing_run_started(run_id)
            with self._lock:
                command_id = self._active_command
                self._starting = None
            store = getattr(self.runtime, "autonomy_store", None)
            if command_id and store is not None:
                try:
                    # The command remains ``claimed`` until Agent has created
                    # its RunRecord.  This callback is the commit point for
                    # actual execution; a crash before it is safely
                    # recoverable instead of being misclassified as a running
                    # side effect.
                    if not store.start_command(
                        self._command_scope, command_id, self._consumer_id, run_id=run_id
                    ):
                        raise SessionServiceError(
                            "could not transition accepted command to running"
                        )
                except Exception as exc:
                    # Executing a new user turn without an accepted Run link
                    # would reintroduce the crash ambiguity this service owns.
                    raise SessionServiceError(
                        "could not persist command Run association"
                    ) from exc

        if agent is not None:
            agent.on_run_started = persist_run_id
            agent.interjection_inbox = self
            agent.ended_meanwhile = EndedMeanwhile(runtime)
        self.runner = SessionRunner(runtime, self._consume, shutdown=shutdown)

    @property
    def session_id(self) -> str:
        return self.runtime.session_state.session_id

    @property
    def closed(self) -> bool:
        return self.runner.state == "closed"

    def start(self) -> None:
        # The directory and the terminal can both call start on the same service.
        with self._lock:
            if self.runner.state == "new":
                self._recover_durable_commands()
                restore_goal(self.runtime)
            self.runner.start()

    @property
    def _command_scope(self) -> str:
        return f"session:{self.session_id}"

    def _recover_durable_commands(self) -> None:
        """Requeue only work whose execution has not started.

        ``running`` is deliberately classified by the store as ``unknown``:
        an Agent may already have invoked an external tool when its process
        disappeared, so replaying would be less reliable than reporting it.
        """
        store = getattr(self.runtime, "autonomy_store", None)
        if store is None:
            return
        try:
            # Queue/Event rendezvous are process-local.  A persisted pending
            # request from a previous process must never look approvable in a
            # new UI unless an explicit resumable interaction protocol exists.
            store.terminate_pending_interactions(
                self._command_scope,
                reason="session process restarted; interaction was not resumed",
            )
            records = store.recover_commands(self._command_scope)
        except Exception as exc:
            raise SessionServiceError(f"could not recover accepted commands: {exc}") from exc
        for record in records:
            payload = record.get("payload", {})
            if payload.get("command") != "turn.submit":
                # Mutating control commands are completed when handled, not
                # replayed as an orphaned queue item.
                continue
            command_id = str(record["command_id"])
            attachment_ids = list(payload.get("attachment_ids", []))
            try:
                attachments = self._attachments(attachment_ids)
            except SessionServiceError:
                # The original attachments may have been removed.  Preserve
                # the accepted record, but do not manufacture a new prompt.
                continue
            with self._lock:
                self._queued[command_id] = {
                    "number": next(self._queue_numbers),
                    "prompt": str(payload.get("prompt", "")),
                    "attachments": attachments,
                    "references": list(payload.get("references") or []),
                    **_quoted(payload.get("quotes")),
                    **_queue_flags(payload),
                }
            self.runtime.event_queue.put((
                "USER_INPUT",
                {
                    "prompt": str(payload.get("prompt", "")),
                    "command_id": command_id,
                    "attachment_ids": attachment_ids,
                    "references": list(payload.get("references") or []),
                    **_quoted(payload.get("quotes")),
                    **_queue_flags(payload),
                },
            ))

    def _require_accepting_input(self) -> None:
        if self.runner.state in {"closing", "closed"}:
            raise SessionClosedError("session is closed")

    def _accept_command(self, command_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Persist a command id before it is allowed to affect a session."""
        store = getattr(self.runtime, "autonomy_store", None)
        if store is None:
            with self._lock:
                if command_id in self._commands:
                    return {"status": self._commands[command_id]}, False
                if len(self._commands) >= 2_000:
                    self._commands.popitem(last=False)
                # Only a durable "accepted" row can be offered again after a lost enqueue.
                self._commands[command_id] = "pending"
                return {}, True
        try:
            return store.accept_command(self._command_scope, command_id, payload)
        except Exception as exc:
            raise SessionServiceError(f"command was not durably accepted: {exc}") from exc

    def _complete_control(self, command_id: str, accepted: bool, result: dict[str, Any]) -> None:
        status = "completed" if accepted else "failed"
        store = getattr(self.runtime, "autonomy_store", None)
        if store is not None:
            store.complete_command(self._command_scope, command_id, result, status=status)
        else:
            with self._lock:
                if command_id in self._commands:
                    self._commands[command_id] = status

    def _queue_input(
        self,
        command_id: str,
        prompt: str,
        attachment_ids: list[str],
        attachments: list[dict[str, object]],
        references: list[dict[str, Any]] | None = None,
        flags: dict[str, bool] | None = None,
        quotes: list[dict[str, Any]] | None = None,
    ) -> None:
        references = list(references or [])
        store = getattr(self.runtime, "autonomy_store", None)
        if store is not None:
            try:
                before = store.get_command(self._command_scope, command_id)
            except Exception as exc:
                raise SessionServiceError(f"could not queue accepted command: {exc}") from exc
            if str(before.get("status")) != "accepted":
                return
            try:
                record = store.queue_command(self._command_scope, command_id)
            except Exception as exc:
                raise SessionServiceError(f"could not queue accepted command: {exc}") from exc
            if record["status"] not in {"queued", "accepted"}:
                return
        with self._lock:
            already = command_id in self._queued
            if not already:
                self._queued[command_id] = {
                    "number": next(self._queue_numbers),
                    "prompt": prompt,
                    "attachments": attachments,
                    "references": references,
                    **_quoted(quotes),
                    **(flags or {}),
                }
        if already:
            return
        self.runtime.event_queue.put((
            "USER_INPUT",
            {
                "prompt": prompt,
                "command_id": command_id,
                "attachment_ids": attachment_ids,
                "references": references,
                **_quoted(quotes),
                **(flags or {}),
            },
        ))

    @staticmethod
    def _answer_digest(answer: Any) -> str:
        encoded = json.dumps(answer, ensure_ascii=False, default=repr)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _attachments(self, attachment_ids: list[str]) -> list[dict[str, object]]:
        if not attachment_ids:
            return []
        try:
            return [
                record.to_dict()
                for record in self.runtime.session_state.attachment_records(attachment_ids)
            ]
        except (AttributeError, ValueError) as exc:
            raise SessionServiceError(str(exc)) from exc

    def _checkpoint(self) -> None:
        store = getattr(self.runtime.agent, "checkpoint_store", None)
        if store is None:
            return
        try:
            store.save(self.runtime.session_state)
        except Exception as exc:
            raise SessionServiceError(f"checkpoint failed: {exc}") from exc

    def _inflight_attachment_ids(self) -> set[str]:
        with self._lock:
            found = set(self._active_attachment_ids)
            for item in self._queued.values():
                for attachment in item.get("attachments") or []:
                    if isinstance(attachment, dict) and attachment.get("id"):
                        found.add(str(attachment["id"]))
            return found

    def add_attachment(self, session_id: str, filename: str, data: bytes) -> dict[str, Any]:
        """Validate and commit an attachment. The web route only transfers bytes."""

        self._require_accepting_input()
        if session_id != self.runtime.session_state.session_id:
            raise SessionServiceError("attachment session does not match")
        store = getattr(self.runtime, "attachment_store", None)
        if store is None:
            raise SessionServiceError("attachment storage is unavailable")
        try:
            record = store.register_bytes(filename, data, self.runtime.session_state.attachments)
        except AttachmentError as exc:
            raise SessionServiceError(str(exc)) from exc
        already_present = record.id in self.runtime.session_state.attachments
        self.runtime.session_state.attachments[record.id] = record
        try:
            self._checkpoint()
        except SessionServiceError:
            if not already_present:
                self.runtime.session_state.attachments.pop(record.id, None)
                try:
                    store.remove(record)
                except AttachmentError:
                    logger.warning("could not remove attachment after checkpoint failure", exc_info=True)
            raise
        return record.to_dict()

    def remove_attachment(self, session_id: str, attachment_id: str) -> None:
        self._require_accepting_input()
        if session_id != self.runtime.session_state.session_id:
            raise SessionServiceError("attachment session does not match")
        record = self.runtime.session_state.attachments.get(attachment_id)
        if record is None:
            raise SessionServiceError("attachment not found")
        if any(
            attachment_id in (message.message.get("attachments") or [])
            for message in getattr(self.runtime.session_state, "message_records", []) or []
        ):
            raise SessionServiceError("attachment is already part of conversation history")
        if attachment_id in self._inflight_attachment_ids():
            raise SessionServiceError("attachment is referenced by a queued or running command")
        store = getattr(self.runtime, "attachment_store", None)
        self.runtime.session_state.attachments.pop(attachment_id, None)
        try:
            self._checkpoint()
        except SessionServiceError:
            self.runtime.session_state.attachments[attachment_id] = record
            raise
        if store is not None:
            try:
                store.remove(record)
            except AttachmentError as exc:
                raise SessionServiceError(str(exc)) from exc

    def stage_reference(self, raw: str) -> dict[str, Any]:
        """Remember a file identity on the draft. This does not read the file."""

        self._require_accepting_input()
        from pathlib import Path

        from ..workspace.references import ReferenceError, identify_reference

        external = self.runtime.agent.executor.permissions.reference_roots(self.runtime.session_state)
        project = Path(
            self.runtime.session_state.project_root or self.runtime.session_state.workspace_dir
        )
        try:
            ref = identify_reference(project, raw, external_roots=external)
        except ReferenceError as exc:
            raise SessionServiceError(str(exc)) from exc
        with self._lock:
            self._staged_references.append(ref)
        return ref

    def staged_references(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._staged_references)

    def submit(
        self,
        prompt: str,
        command_id: str | None = None,
        attachment_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        references: list[dict[str, Any]] | None = None,
        *,
        quotes: list[dict[str, Any]] | None = None,
        own_turn: bool = False,
        blocks_added: bool = False,
    ) -> dict[str, Any]:
        """Queue a message. With ``own_turn`` it never becomes part of the turn in progress.

        ``blocks_added``: nobody typed it; it goes on after a suggested block was put on.
        """
        self._require_accepting_input()
        self.touch()
        cleaned = self._with_mcp_prompt(without_notes(prompt).strip())
        try:
            quoted = clean_quotes(quotes)
        except ValueError as exc:
            raise SessionServiceError(str(exc)) from exc
        attachment_ids = list(attachment_ids or [])
        attachments = self._attachments(attachment_ids)
        from ..workspace.documents import (
            DocumentError,
            render_documents,
            restore_copies,
        )
        from ..workspace.references import ReferenceError, prepare_submission_references

        try:
            state = self.runtime.session_state
            folder = None
            if getattr(state, "documents", None):
                folder = self.runtime.agent.executor.permissions.temporary_folder(state)
                restore_copies(state, folder)
            document_text = render_documents(state, list(document_ids or []), folder)
        except DocumentError as exc:
            raise SessionServiceError(str(exc)) from exc
        if document_text:
            cleaned = f"{cleaned}\n\n{document_text}".strip()
        project_root = self.runtime.session_state.project_root or self.runtime.session_state.workspace_dir
        external = self.runtime.agent.executor.permissions.reference_roots(self.runtime.session_state) if references or self._staged_references or "@[" in cleaned else []
        with self._lock:
            staged = list(self._staged_references)
            if references is None:
                supplied = staged
            else:
                supplied = list(references)
        try:
            mentions, tokens = self._mentions(prompt)
            prepared = prepare_submission_references(
                project_root, supplied, cleaned, external_roots=external, no_files=tokens,
            ) + mentions
        except ReferenceError as exc:
            raise SessionServiceError(str(exc)) from exc
        if not cleaned and not attachments and not prepared and not quoted:
            raise SessionServiceError("prompt or attachment is required")
        accepted = self._accept_input(
            command_id, cleaned, attachment_ids, attachments, prepared,
            _queue_flags({"own_turn": own_turn or blocks_added, "blocks_added": blocks_added}), quoted,
        )
        if references is None and not accepted["payload"]["duplicate"]:
            with self._lock:
                self._staged_references.clear()
        return accepted

    def _mentions(self, prompt: str) -> tuple[list[dict[str, Any]], set[str]]:
        """The presets and the other conversations the user names, and what of it is written like a file."""
        state = self.runtime.session_state
        if "@" not in prompt or is_side_session(state.session_id):
            return [], set()
        works = getattr(getattr(self.runtime, "session_tools", None), "works", None)
        own = (getattr(state, "work", None) or {}).get("id")
        presets = {work.name: work.id for work in reversed(works.all()) if work.id != own} if works is not None else {}
        store = getattr(self.runtime.agent, "checkpoint_store", None)
        root = state.project_root or state.workspace_dir
        return find_mentions(
            split_captures(prompt)[0], presets, lambda: store.list_recent_sessions(limit=_NAMED_SESSIONS) if store is not None else (),
            lambda path: (root / path).is_file(),
        )

    def start_plan(
        self, prompt: str, command_id: str | None = None, *, permission_mode: str | None = None,
    ) -> dict[str, Any]:
        """Leave Plan mode and send ``prompt``, the go-ahead for the plan that was written there.

        Sent again with the same ``command_id`` it does nothing twice: the mode is already changed then.
        """
        state = self.runtime.session_state
        if state.plan_manager.status in {"empty", "completed"}:
            raise coded(SessionServiceError("there is no plan to start"), "error.no_plan")
        if ceiling_for(state) != "agent":
            permission, _interaction = state.authorization.effective_modes("default")
            self.set_execution_policy(
                interaction_mode="agent",
                permission_mode=permission_mode or ("default" if permission == "plan" else None),
            )
        return self.submit(prompt, command_id, references=[], own_turn=True)

    def run_user_command(self, command: str, command_id: str | None = None) -> dict[str, Any]:
        """Queue a shell command the person typed. It runs as them, unsandboxed, and starts no model request.

        Only an interface may call this, and only with what a person typed there.
        """
        self._require_accepting_input()
        self.touch()
        cleaned = command.strip()
        if not cleaned:
            raise SessionServiceError("command is required")
        return self._accept_input(
            command_id, f"{USER_COMMAND_PREFIX}{cleaned}", [], [], [], {"own_turn": True, "shell": True},
        )

    def _accept_input(
        self,
        command_id: str | None,
        cleaned: str,
        attachment_ids: list[str],
        attachments: list[dict[str, object]],
        prepared: list[dict[str, Any]],
        flags: dict[str, bool],
        quotes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        command_id = command_id or uuid4().hex
        record, fresh = self._accept_command(command_id, {
            "command": "turn.submit", "prompt": cleaned,
            "attachment_ids": attachment_ids,
            "references": prepared,
            **_quoted(quotes),
            **flags,
        })
        queued = not self.runtime.agent_idle.is_set() or not self.runtime.event_queue.empty()
        if fresh or record.get("status") == "accepted":
            self._queue_input(command_id, cleaned, attachment_ids, attachments, prepared, flags, quotes)
        return self.publisher.publish(
            "command.accepted",
            {
                "command_id": command_id,
                "command": "turn.submit",
                "prompt": cleaned,
                "attachments": attachments,
                "references": prepared,
                **_quoted(quotes),
                "queued": queued,
                "duplicate": not fresh,
            },
        ).to_dict()

    def _with_mcp_prompt(self, text: str) -> str:
        """The message with the text of the MCP prompt that its command names, or the message itself."""
        command, _, rest = text.partition(" ")
        if not command.lower().startswith(f"/{MCP_TOOL_PREFIX}"):
            return text
        for server in self.mcp_servers():
            prompt = next((item for item in server["prompts"] if item["command"] == command.lower()), None)
            if prompt is None:
                continue
            arguments = mcp_prompt_arguments(rest, [item["name"] for item in prompt["arguments"]])
            missing = [item["name"] for item in prompt["arguments"] if item["required"] and not arguments.get(item["name"])]
            if missing:
                raise coded(
                    SessionServiceError(f"{command} needs: {', '.join(missing)}"),
                    "error.mcp_prompt_arguments", usage=mcp_prompt_usage(prompt), missing=", ".join(missing),
                )
            try:
                filled = self.runtime.mcp_manager.get_prompt(server["name"], prompt["name"], arguments)
            except ValueError as exc:
                raise coded(
                    SessionServiceError(f"MCP server {server['name']!r} did not give the prompt: {exc}"),
                    "error.mcp_prompt", server=server["name"], detail=exc,
                ) from exc
            return f"{text}\n\n{filled}".strip()
        return text

    def rewind_files(self, message_id: str) -> dict[str, Any]:
        """Files changed since ``message_id`` and what :meth:`rewind` can do with each."""
        state = self.runtime.session_state
        try:
            kept, dropped = state.calls_split_at(state.user_message_index(message_id))
            plan = SessionChangeJournal(state).rewind_plan(dropped, kept)
        except (HistoryRewriteError, ChangeJournalError) as exc:
            raise SessionServiceError(str(exc)) from exc
        files = [{key: value for key, value in row.items() if key != "shell_calls"} for row in plan["files"]]
        for row, source in zip(files, plan["files"], strict=True):
            commands = [self._command_of(call_id) for call_id in source["shell_calls"]]
            if commands:
                row["during"] = commands[-1]
        return {"files": files, "revision": plan["revision"]}

    def _command_of(self, call_id: str) -> str:
        """The start of a shell call's command, or "shell" for one that a subagent made."""
        execution = self.runtime.session_state.tool_executions.get(call_id)
        arguments = execution.call.arguments if execution is not None else {}
        text = " ".join(str(arguments.get("command") or "").split())
        return (text if len(text) <= 60 else f"{text[:59]}…") or "shell"

    def rewind_points(self) -> list[dict[str, Any]]:
        """The messages that started a turn, oldest first: what :meth:`rewind` and :meth:`take_back` accept."""
        points: list[dict[str, Any]] = []
        for record in list(self.runtime.session_state.message_records):
            if record.source == USER_INPUT_SOURCE and record.message.get("role") == "user":
                text, _files = split_captures(str(record.message.get("content") or ""))
                quotes = record.message.get("quotes") or []
                points.append({
                    "number": len(points) + 1, "message_id": record.id, "prompt": text or (shown_quote(quotes[0]) if quotes else ""),
                    "images": len(record.message.get("attachments") or []),
                })
        return points

    def rewind(
        self, message_id: str, command_id: str, prompt: str | None = None, *, files_revision: str | None = None,
    ) -> dict[str, Any]:
        """Forget the turn started by ``message_id`` and everything after it,
        then send that message again, or ``prompt`` in its place. Files,
        images and quotes that came with it are sent again either way.

        With the ``revision`` of :meth:`rewind_files`, the files it lists go
        back to how they were before that turn. Without it files stay as they are.
        """
        self._require_accepting_input()
        if prompt is not None and not prompt.strip():
            raise SessionServiceError("prompt cannot be empty")
        again = prompt is None and self._only_said_blocks(message_id)
        original, attachment_ids, quotes, _restored = self._drop_from(message_id, files_revision)
        files = attached_part(original)
        if prompt is not None and files and not attached_part(prompt):
            prompt = f"{prompt.rstrip()}\n\n{files}"
        return self.submit(
            original if prompt is None else prompt, command_id, attachment_ids, references=[], quotes=quotes,
            blocks_added=again,
        )

    def _only_said_blocks(self, message_id: str) -> bool:
        records = self.runtime.session_state.message_records
        message = next((record.message for record in records if record.id == message_id), {})
        return bool((message.get(BLOCKS_KEY) or {}).get("said"))

    def take_back(self, message_id: str, *, files_revision: str | None = None) -> dict[str, Any]:
        """Like :meth:`rewind`, but give the message back to be changed instead of sending it again.

        Its images wait for the next message and its quotes stand as lines above the
        text, where they can be changed too. ``files`` names what else was
        added to it and has to be added again.
        """
        self._require_accepting_input()
        original, attachment_ids, quotes, restored = self._drop_from(message_id, files_revision)
        typed, files = split_captures(original)
        prompt = shown_words(typed, quotes)
        drafts = getattr(self.runtime, "draft_attachments", None)
        images = drafts.put_back(attachment_ids) if drafts is not None and attachment_ids else []
        self.touch()
        return {
            "prompt": prompt, "files": files, "restored": restored,
            "images": [record.filename for record in images],
        }

    def _drop_from(self, message_id: str, files_revision: str | None) -> tuple[str, list[str], list[dict[str, Any]], list[str]]:
        """Cut the history before ``message_id``; its text, images and quotes, and the files that were restored."""
        restored: list[str] = []
        with self._lock:
            if not self._is_quiet():
                raise coded(
                    SessionServiceError(
                        "wait until the session is idle, with nothing queued or running in the background"
                    ),
                    "error.rewind_busy",
                )
            state = self.runtime.session_state
            try:
                index = state.user_message_index(message_id)
            except HistoryRewriteError as exc:
                raise SessionServiceError(str(exc)) from exc
            message = state.message_records[index].message
            original = str(message.get("content") or "")
            attachment_ids = [
                str(item) for item in message.get("attachments") or [] if isinstance(item, str)
            ]
            quotes = list(message.get("quotes") or [])
            if files_revision is not None:
                # First, so a refused restore leaves the conversation alone.
                kept, dropped = state.calls_split_at(index)
                try:
                    with change_operation(self):
                        restored = SessionChangeJournal(state).rewind(dropped, kept, expected_revision=files_revision)
                except (ChangeJournalError, ChangeBusyError) as exc:
                    raise SessionServiceError(str(exc)) from exc
            runs_before = {run.run_id: (run.root_run_id or run.run_id) for run in state.runs.values()}
            try:
                state.truncate_history(index)
            except HistoryRewriteError as exc:
                raise SessionServiceError(str(exc)) from exc
            # The record of a turn the user took back should not be recalled later.
            memory = getattr(self.runtime.agent, "memory", None)
            if memory is not None:
                memory.discard_turns(state, [root for run_id, root in runs_before.items() if run_id not in state.runs])
            # What is left still fills part of the context, and the interfaces show how much.
            state.request_context_breakdown = self._preview_context() or {}
            self.publisher.history_rewritten()
            self._checkpoint()
        return original, attachment_ids, quotes, restored

    def interjection_waiting(self) -> bool:
        """Whether ``take_interjections`` would hand over a message now."""
        with self._lock:
            head = next((item for item in self._queued.items() if item[0] not in self._cancelled), None)
            # One the store would not give out must not end every wait of the turn.
            return head is not None and head[0] != self._unclaimed and _joins_a_turn(head[1])

    def take_interjections(self) -> list[dict[str, Any]]:
        """Hand queued text messages to the running root turn, oldest first.

        Stops at the first message that has to start its own turn (a slash
        command, one with attachments, or one sent as ``own_turn``), so nothing
        overtakes it.
        """
        state = self.runtime.session_state
        if getattr(state, "agent_task_id", None) is not None:
            return []
        run = getattr(state, "active_run", lambda: None)()
        run_id = str(getattr(run, "run_id", "") or "")
        store = getattr(self.runtime, "autonomy_store", None)
        taken: list[tuple[str, dict[str, Any]]] = []
        with self._lock:
            for command_id, item in list(self._queued.items()):
                if command_id in self._cancelled:
                    continue
                if not _joins_a_turn(item):
                    break
                if store is not None and (
                    store.claim_command(self._command_scope, command_id, self._consumer_id) is None
                    or not store.start_command(
                        self._command_scope, command_id, self._consumer_id, run_id=run_id
                    )
                ):
                    self._unclaimed = command_id
                    break
                del self._queued[command_id]
                self._absorbed.add(command_id)
                taken.append((command_id, item))
        delivered: list[dict[str, Any]] = []
        for command_id, item in taken:
            try:
                prompt, captured = capture_turn(
                    self.runtime, str(item.get("prompt") or ""), list(item.get("references") or []),
                )
            except Exception as exc:
                self.interjection_rejected(command_id, f"could not read a referenced file: {exc}")
                continue
            with self._lock:
                self._interjected[command_id] = {
                    "prompt": prompt, "references": captured, "run_id": run_id, **_quoted(item.get("quotes")),
                }
            delivered.append({"command_id": command_id, "prompt": prompt, **_quoted(item.get("quotes"))})
        return delivered

    def interjection_delivered(self, command_id: str, message_index: int) -> None:
        """Record that the running turn added the message to its context."""
        with self._lock:
            info = self._interjected.pop(command_id, {})
        self._close_interjection(command_id, {"run_id": info.get("run_id", ""), "interjected": True}, "completed")
        state = self.runtime.session_state
        payload: dict[str, Any] = {
            "command_id": command_id,
            "prompt": str(info.get("prompt", "")),
            "message_index": message_index,
            **_quoted(info.get("quotes")),
        }
        if info.get("references"):
            payload["references"] = info["references"]
        # The turn it joins may be one that an event started, not the person's last message.
        running = self.publisher.display.root
        turn_id = running["turn_id"] if running is not None else (
            f"{state.session_id}:{getattr(state, 'active_turn_start_message_index', 0)}"
        )
        self.publisher.publish("turn.interjected", payload, turn_id=turn_id)

    def interjection_rejected(self, command_id: str, reason: str) -> None:
        """Report a message the running turn did not take, such as one a hook denied."""
        with self._lock:
            self._interjected.pop(command_id, None)
        self._close_interjection(command_id, {"error": reason}, "failed")
        self.publisher.publish(
            "command.rejected", {"command_id": command_id, "command": "turn.submit", "reason": reason},
        )

    def _close_interjection(self, command_id: str, result: dict[str, Any], status: str) -> None:
        store = getattr(self.runtime, "autonomy_store", None)
        if store is None:
            return
        try:
            store.complete_command(self._command_scope, command_id, result, status=status)
        except Exception:
            logger.warning("could not persist interjection outcome", exc_info=True)

    def stop_current(self, command_id: str | None = None) -> dict[str, Any]:
        """Stop the turn that holds execution. Queued messages stay queued."""

        return self._stop(command_id, cancel_queued=False, command="turn.cancel")

    def stop_all(self, command_id: str | None = None) -> dict[str, Any]:
        """Stop the current turn and cancel every message that has not started."""

        return self._stop(command_id, cancel_queued=True, command="turn.cancel_all")

    def _stop(
        self, command_id: str | None, *, cancel_queued: bool, command: str,
    ) -> dict[str, Any]:
        self._require_accepting_input()
        command_id = command_id or uuid4().hex
        _record, fresh = self._accept_command(command_id, {
            "command": command, "cancel_queued": cancel_queued,
        })
        cancelled_queued = 0
        if fresh:
            store = getattr(self.runtime, "autonomy_store", None)
            waiting = self._waiting_message()
            if waiting and store is not None:
                store.cancel_command(
                    self._command_scope, waiting["command_id"], reason="stopped before execution",
                )
            self.runtime.cancellation_event.set()
            if getattr(self.runtime.session_state, "goal", None) is not None:
                pause_goal(self.runtime, "stopped")
            run = getattr(self.runtime.session_state, "active_run", lambda: None)()
            if run is not None and run.status == "running":
                run.status = "cancelling"
            self._cancel_interactions(close=False)
            if cancel_queued:
                with self._lock:
                    self._cancelled.update(self._queued)
                    cancelled_queued = len(self._queued)
                    targets = tuple(self._queued)
                if store is not None:
                    for target in targets:
                        store.cancel_command(
                            self._command_scope, target, reason="cancelled with current execution"
                        )
            if store is not None:
                store.complete_command(
                    self._command_scope, command_id,
                    {"cancel_queued": cancel_queued}, status="completed",
                )
        return self.publisher.publish(
            "command.accepted",
            {
                "command_id": command_id,
                "command": command,
                "duplicate": not fresh,
                "cancelled_queued": cancelled_queued if fresh else 0,
            },
        ).to_dict()

    def queued_messages(self) -> list[dict[str, Any]]:
        """Messages that wait for their turn, oldest first, each with its ``number``."""
        with self._lock:
            return [
                {"command_id": command_id, **turn}
                for command_id, turn in self._queued.items()
                if command_id not in self._cancelled
            ]

    def change_goal(self, action: str) -> dict[str, Any]:
        """Pause, resume or clear the goal now, also while a turn runs. That turn is not stopped."""
        self._require_accepting_input()
        change = {"pause": pause_goal, "resume": resume_goal, "clear": clear_goal}.get(action)
        if change is None:
            raise SessionServiceError(f"unknown goal action: {action}")
        self.touch()
        try:
            change(self.runtime)
        except GoalError as exc:
            raise SessionServiceError(str(exc)) from exc
        return {"goal": goal_view(self.runtime)}

    def _directory_wait(self) -> str:
        """Why this session waits for its directory, or "" while it does not."""
        coordinator = getattr(self.runtime, "directory_coordinator", None)
        return (coordinator.waiting_reason(self.session_id) or "") if coordinator is not None else ""

    def _waiting_message(self) -> dict[str, Any] | None:
        """The message taken off the queue whose turn waits for the directory and has not started."""
        with self._lock:
            message = self._starting
        return message if message is not None and self._directory_wait() else None

    def cancel_queued(self, command_id: str, target_command_id: str) -> dict[str, Any]:
        self._require_accepting_input()
        if not command_id or not target_command_id:
            raise SessionServiceError("command_id and target_command_id are required")
        record, fresh = self._accept_command(command_id, {
            "command": "turn.cancel_queued", "target_command_id": target_command_id,
        })
        with self._lock:
            queued = target_command_id in self._queued
            if fresh and queued:
                self._cancelled.add(target_command_id)
        waiting = self._waiting_message() if fresh and not queued else None
        ends_wait = waiting is not None and waiting["command_id"] == target_command_id
        if fresh:
            store = getattr(self.runtime, "autonomy_store", None)
            # A message waiting for the directory is already claimed. Make the
            # cancellation durable before waking the waiter or acknowledging it.
            if store is not None and (queued or ends_wait):
                cancelled = store.cancel_command(
                    self._command_scope, target_command_id, reason="cancelled before execution"
                )
                if ends_wait and cancelled is None:
                    ends_wait = False
            if ends_wait:
                with self._lock:
                    if self._active_command == target_command_id:
                        self.runtime.cancellation_event.set()
            queued = queued or ends_wait
            self._complete_control(command_id, queued, {"target_command_id": target_command_id, "cancelled": queued})
        else:
            queued = record.get("status") == "completed"
        event_type = "command.accepted" if queued else "command.rejected"
        return self.publisher.publish(event_type, {
            "command_id": command_id,
            "command": "turn.cancel_queued",
            "target_command_id": target_command_id,
            "duplicate": not fresh,
            "reason": "" if queued else "queued instruction is no longer pending",
        }).to_dict()

    def respond_interaction(
        self, command_id: str, request_id: str, answer: Any
    ) -> dict[str, Any]:
        self._require_accepting_input()
        if not command_id:
            raise SessionServiceError("command_id is required")
        record, fresh = self._accept_command(command_id, {
            "command": "interaction.respond", "request_id": request_id,
            "answer_sha256": self._answer_digest(answer),
        })
        resolver = getattr(self.interactions, "resolve", None)
        resolved = bool(resolver(request_id, answer)) if fresh and callable(resolver) else False
        if fresh:
            self._complete_control(command_id, resolved, {"request_id": request_id, "resolved": resolved})
        else:
            resolved = record.get("status") == "completed"
        event_type = "command.accepted" if resolved else "command.rejected"
        return self.publisher.publish(event_type, {
            "command_id": command_id,
            "command": "interaction.respond",
            "request_id": request_id,
            "duplicate": not fresh,
            "reason": "" if resolved else "interaction is no longer pending",
        }).to_dict()

    def set_model(self, model: str) -> dict[str, Any]:
        self._require_accepting_input()
        set_session_model(self.runtime, model)
        return self.summary()

    def set_effort(self, effort: str) -> dict[str, Any]:
        self._require_accepting_input()
        set_session_effort(self.runtime, effort)
        return self.summary()

    def blocks(self) -> dict[str, Any]:
        """The blocks of this conversation, what each costs, and which are on."""
        tools = getattr(self.runtime, "session_tools", None)
        if tools is None:
            raise SessionServiceError("this session has no blocks")
        return tools.describe()

    def set_blocks(self, chosen: Sequence[str] | None, works: Sequence[str] | None = None) -> dict[str, Any]:
        """Put this conversation together from other blocks, from the next turn on. None follows the settings again.

        ``works``: the presets it can call on. None leaves them as they are.
        """
        with self._lock:
            self._require_accepting_input()
            state = self.runtime.session_state
            if chosen is not None and (unknown := [name for name in chosen if name not in {*BLOCK_IDS, *PRESETS, *RETIRED}]):
                raise coded(SessionServiceError(f"unknown block: {unknown[0]}"), "error.block_unknown", name=unknown[0])
            previous = state.blocks, state.works, state.called_works
            state.blocks = None if chosen is None else list(expand(chosen))
            if works is not None and (tools := getattr(self.runtime, "session_tools", None)) is not None:
                tools.choose_works(works)
            # A turn that runs saves the session itself, and keeps the tools it began with.
            if self.runtime.agent_idle.is_set():
                store = getattr(self.runtime.agent, "checkpoint_store", None)
                if store is not None:
                    try:
                        store.save(state)
                    except Exception as exc:
                        state.blocks, state.works, state.called_works = previous
                        raise SessionServiceError(f"checkpoint failed: {exc}") from exc
                self.runtime.agent.refresh_tools()
            return self.blocks()

    def works(self) -> dict[str, Any]:
        """The works a conversation can go on as, and the one it is; Wright as the settings make it has no id."""
        tools = getattr(self.runtime, "session_tools", None)
        if tools is None or tools.works is None:
            raise SessionServiceError("this session has no works")
        current = getattr(self.runtime.session_state, "work", None) or {}
        rows = [{"id": work.id, "name": work.name, "description": work.description} for work in tools.works.all()]
        return {"works": rows, "current": str(current.get("id") or ""), "name": str(current.get("name") or "")}

    def set_work(self, chosen: str | Work) -> dict[str, Any]:
        """Go on as another work, from the next turn on; empty for Wright as the settings make it.

        Its model comes along where it names one, unless a turn runs. A ``Work`` is one that is not saved: the
        conversation keeps to it as it is given.
        """
        with self._lock:
            self._require_accepting_input()
            state = self.runtime.session_state
            tools = getattr(self.runtime, "session_tools", None)
            if tools is None or tools.works is None:
                raise SessionServiceError("this session has no works")
            idle = self.runtime.agent_idle.is_set()
            draft = chosen if isinstance(chosen, Work) else None
            work_id = draft.id if draft else str(chosen)
            blocks = None
            if not work_id or work_id == DEFAULT_WORK:
                state.work = None
                if draft is not None and draft.blocks is not None:
                    blocks = list(draft.blocks)
                if draft is not None and draft.instructions != tools.works.get(DEFAULT_WORK).instructions:
                    state.work = draft_snapshot(draft)
            else:
                try:
                    work = draft or tools.works.get(work_id)
                except WorkError as exc:
                    raise coded(SessionServiceError(str(exc)), "error.work", reason=str(exc)) from exc
                if work.model and idle:
                    set_session_model(self.runtime, work.model)
                if work.effort and idle:
                    set_session_effort(self.runtime, work.effort)
                state.work = draft_snapshot(work) if draft else work.snapshot()
            state.blocks, state.works = blocks, None
            # A turn that runs saves the session itself, and keeps the tools it began with.
            if idle:
                store = getattr(self.runtime.agent, "checkpoint_store", None)
                if store is not None:
                    store.save(state)
                self.runtime.agent.refresh_tools()
            return self.summary()

    def context_breakdown(self) -> dict[str, Any]:
        """What fills the context.

        While idle, that is what the next request will send, so turning an MCP
        server off or a plan change shows at once. While a request runs, it is
        the one in flight.
        """
        state = self.runtime.session_state
        breakdown = getattr(state, "request_context_breakdown", None)
        idle = getattr(self.runtime, "agent_idle", None)
        if not isinstance(breakdown, dict) or not breakdown or (idle is not None and idle.is_set()):
            last, breakdown = breakdown, self._preview_context() or breakdown or empty_context(
                getattr(self.runtime.llm, "context_limit", None)
            )
            # Nothing is recalled before there is a message, so say what came along with the last one.
            breakdown = {**breakdown, "recalled": last_recalled(last)}
        return calibrate(breakdown, getattr(state, "context_history", ()))

    def _preview_context(self) -> dict[str, Any] | None:
        """Estimate the next request until a real one has been assembled.

        Snapshots are frequent; the estimate only changes with the transcript
        and the visible tools, so it is cached on those.
        """
        agent = getattr(self.runtime, "agent", None)
        preview = getattr(agent, "preview_context", None)
        if not callable(preview):
            return None
        state = self.runtime.session_state
        plan = getattr(state, "plan_manager", None)
        key = (
            len(getattr(state, "message_records", ()) or ()),
            tuple(getattr(state, "disabled_mcp_servers", ()) or ()),
            repr(getattr(state, "blocks", None)),
            repr((getattr(state, "work", None), getattr(state, "works", None), getattr(state, "called_works", None))),
            repr(plan.snapshot()) if plan is not None and hasattr(plan, "snapshot") else "",
            getattr(self.runtime.llm, "context_limit", None),
        )
        cached = getattr(self, "_context_preview", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        try:
            result = preview()
        except Exception:
            logger.debug("context preview failed", exc_info=True)
            return None
        self._context_preview = (key, result)
        return result

    def context_usage(self) -> dict[str, Any]:
        """What fills the context, and what the conversation has used so far."""
        usage = self.runtime.session_state.session_usage()
        return {
            "context": self.context_breakdown(),
            "usage": {**vars(usage), "cost_usd": round(usage.cost_usd, 6) if usage.cost_known else None},
        }

    def session_changes(self, wanted: str = "") -> dict[str, Any]:
        """The files this conversation changed. ``wanted`` adds the diff of one, by number or path, or of ``all``."""
        journal = SessionChangeJournal(self.runtime.session_state)
        rows = [
            {"number": number, **{key: item[key] for key in ("path", "additions", "deletions", "committed")}, "kind": item.get("kind", "")}
            for number, item in enumerate(journal.projection()["changes"], 1)
        ]
        if not wanted:
            return {"changes": rows}
        path = wanted.removeprefix("./")
        chosen = [row for row in rows if wanted in {"all", str(row["number"])} or path == row["path"]]
        # A name alone is enough while it is the only one.
        if not chosen and len(named := [row for row in rows if row["path"].endswith("/" + path)]) == 1:
            chosen = named
        if not chosen:
            return {"changes": rows, "unknown": wanted}
        patches = [journal.patch(row["path"]) for row in chosen]
        return {"changes": rows, "patches": [
            {"path": item["path"], "patch": item["patch"], "reason": item.get("reason") or ""} for item in patches
        ]}

    def opened_paths(self) -> list[dict[str, Any]]:
        return opened_paths(self)

    def open_path(self, path: str, *, write: bool = False) -> dict[str, Any]:
        return open_path(self, path, write=write)

    def close_path(self, path: str) -> dict[str, Any]:
        return close_path(self, path)

    def mcp_servers(self) -> list[dict[str, Any]]:
        """Configured MCP servers as this conversation sees them."""
        manager = getattr(self.runtime, "mcp_manager", None)
        if manager is None:
            return []
        agent = getattr(self.runtime, "agent", None)
        return project_mcp_servers(
            manager.servers(),
            self.runtime.session_state.disabled_mcp_servers,
            getattr(agent, "tool_schemas", None) or (),
            getattr(agent, "_tool_names", None),
        )

    def set_mcp_server(self, name: str, enabled: bool) -> list[dict[str, Any]]:
        """Turn one connected server on or off for later requests of this conversation.

        Only while idle: the tool list of a request in flight is already fixed,
        and the schemas the next request sends change, so its prompt cache
        starts over.
        """
        with self._lock:
            self._require_accepting_input()
            if not self.runtime.agent_idle.is_set() or self._interaction_snapshot():
                raise SessionServiceError(
                    "a turn is still executing; change MCP servers when the session is idle"
                )
            row = next((item for item in self.mcp_servers() if item["name"] == name), None)
            if row is None:
                raise SessionServiceError(f"unknown MCP server: {name}")
            if not row["toggleable"]:
                raise SessionServiceError(f"MCP server {name} is not connected")
            state = self.runtime.session_state
            previous_disabled = list(state.disabled_mcp_servers)
            if enabled:
                state.disabled_mcp_servers[:] = [item for item in previous_disabled if item != name]
            elif name not in previous_disabled:
                state.disabled_mcp_servers.append(name)
            store = getattr(self.runtime.agent, "checkpoint_store", None)
            if store is not None:
                try:
                    store.save(state)
                except Exception as exc:
                    state.disabled_mcp_servers[:] = previous_disabled
                    raise SessionServiceError(f"checkpoint failed: {exc}") from exc
            rows = self.mcp_servers()
        self.publisher.publish("session.mcp_updated", {"mcp_servers": rows})
        return rows

    def reconnect_mcp_server(self, name: str) -> list[dict[str, Any]]:
        """Connect a server again. Returns at once; its new state follows as ``session.mcp_updated``."""
        with self._lock:
            self._require_accepting_input()
            row = next((item for item in self.mcp_servers() if item["name"] == name), None)
            if row is None:
                raise SessionServiceError(f"unknown MCP server: {name}")
            if row["reason"] == "config":
                raise SessionServiceError(f"{row['error']}. Correct the file, then start a new session")
            if row["status"] == "untrusted":
                raise SessionServiceError(f"MCP server {name} was not approved; use /mcp trust {name}")
            if row["status"] in {"connected", "disabled"} and not self.runtime.agent_idle.is_set():
                raise SessionServiceError("a turn is still executing; reconnect MCP servers when the session is idle")
        self.runtime.mcp_manager.reconnect(name, wait=False)
        return self.mcp_servers()

    def trust_mcp_server(self, name: str, approved: bool) -> list[dict[str, Any]]:
        """Answer for a server this repository brings along. The answer is kept; an approved one connects now."""
        with self._lock:
            self._require_accepting_input()
            row = next((item for item in self.mcp_servers() if item["name"] == name), None)
            if row is None:
                raise SessionServiceError(f"unknown MCP server: {name}")
            if row["status"] != "untrusted":
                raise SessionServiceError(f"MCP server {name} is not waiting for approval")
            try:
                self.runtime.project_mcp.decide(name, approved)
            except OSError as exc:
                raise SessionServiceError(f"could not save the answer: {exc}") from exc
        return self.mcp_servers()

    def project_hooks(self) -> dict[str, Any]:
        """The hooks this repository brings along and whether they run here."""
        hooks = getattr(self.runtime, "project_hooks", None)
        return hooks.view() if hooks is not None else {"status": "none", "files": [], "hooks": [], "problems": []}

    def trust_project_hooks(self, approved: bool) -> dict[str, Any]:
        """Answer for the repository's hooks. The answer is kept, and holds for this session from now on."""
        with self._lock:
            self._require_accepting_input()
            if self.project_hooks()["status"] == "none":
                raise coded(SessionServiceError("this project brings no hooks along"), "error.no_project_hooks")
            try:
                self.runtime.project_hooks.decide(approved)
            except OSError as exc:
                raise SessionServiceError(f"could not save the answer: {exc}") from exc
            view = self.project_hooks()
        self.publisher.publish("session.hooks_updated", {"project_hooks": view})
        return view

    def skills(self) -> list[dict[str, Any]]:
        """Every skill on disk and whether the model is offered it."""
        catalog = getattr(self.runtime, "skills", None)
        return [] if catalog is None else catalog.rows()

    def set_skill(self, skill_id: str, enabled: bool) -> list[dict[str, Any]]:
        """Turn one skill on, or off for this project, in settings; it applies from the next request.

        Only the catalog reminder at the end of the request changes, so the
        cached prefix stays valid and this works mid-turn too.
        """
        catalog = getattr(self.runtime, "skills", None)
        if catalog is None:
            raise SessionServiceError("this session has no skills")
        try:
            catalog.set_enabled(skill_id, enabled, here=True)
        except SkillNotFoundError as exc:
            raise SessionServiceError(str(exc)) from exc
        except SettingsError as exc:
            raise SessionServiceError(f"could not save skills.disabled: {exc}") from exc
        return self.skills()

    def set_execution_policy(
        self,
        *,
        interaction_mode: str | None = None,
        permission_mode: str | None = None,
        execution_mode: str | None = None,
    ) -> dict[str, Any]:
        """Change what the session may do.

        What runs without asking can change at any time: a tool in flight keeps
        the grant it received, and the new mode is used the next time permission
        is resolved. Everything else changes what the turn is about, or where it
        runs, and waits until the session is idle.
        """

        with self._lock:
            self._require_accepting_input()
            state = self.runtime.session_state
            working = not self.runtime.agent_idle.is_set() or bool(self._interaction_snapshot())
            if working and (
                interaction_mode is not None or execution_mode is not None
                or "plan" in (permission_mode, state.authorization.permission_mode)
            ):
                raise coded(
                    SessionServiceError("a turn is still executing; change the mode when the session is idle"), "error.mode_busy",
                )
            if not working:
                if execution_mode is not None:
                    if self._inherits_execution_mode(state):
                        raise SessionServiceError(
                            "child sessions inherit the root execution mode and cannot change it"
                        )
                    if execution_mode != state.execution_mode and not self._is_quiet():
                        raise SessionServiceError(
                            "execution mode requires an idle conversation with no queued work, live commands or child tasks"
                        )
                return self._change_modes(
                    interaction_mode=interaction_mode, permission_mode=permission_mode, execution_mode=execution_mode,
                )
        # Without the lock, which the working thread may need while it holds the permissions.
        return self._change_modes(permission_mode=permission_mode)

    def _change_modes(self, **modes: str | None) -> dict[str, Any]:
        state = self.runtime.session_state
        previous = state.authorization.permission_mode
        try:
            self.runtime.permissions.set_modes(state, **modes)
        except (ValueError, OSError, RuntimeError) as exc:
            raise SessionServiceError(str(exc)) from exc
        if modes.get("permission_mode") == "bypass" and previous != "bypass":
            self._grant_project_auto_network(state)
        return {
            "session_id": state.session_id,
            "interaction_mode": state.authorization.interaction_mode,
            "permission_mode": state.authorization.permission_mode,
            "execution_mode": state.execution_mode,
            "effective": "next permission resolution",
        }

    def start_in_mode(self, permission_mode: str) -> None:
        """Take the mode of the command line, before the session starts to work."""
        self._change_modes(permission_mode=permission_mode)

    def _grant_project_auto_network(self, state) -> None:
        """Entering bypass in the sandbox also opts this session into network.

        It is an ordinary session grant: visible in the Permissions tab and
        revocable there. Saving bypass again does not restore it once
        revoked; only switching into the mode does. Host mode has no network
        isolation to relax, and a failed grant leaves network asking.
        """
        if state.execution_mode != "sandbox" or state.authorization.interaction_mode != "agent":
            return
        permissions = self.runtime.permissions
        try:
            snapshot = permissions.snapshot(state)
            if sandbox_network_granted(snapshot.rules, snapshot.settings, execution_mode="sandbox"):
                return
            permissions.grant_resource(
                state,
                self.runtime.agent.executor.backend,
                {"kind": "sandbox_network"},
                "session",
                snapshot.version,
            )
        except Exception:
            logger.warning("could not grant sandbox network for bypass", exc_info=True)

    def add_document(self, session_id: str, filename: str, data: bytes) -> dict[str, Any]:
        self._require_accepting_input()
        if session_id != self.runtime.session_state.session_id:
            raise SessionServiceError("document session does not match")
        from ..workspace.documents import DocumentError, store_document

        try:
            record = store_document(self.runtime.session_state, filename, data)
        except DocumentError as exc:
            raise SessionServiceError(str(exc)) from exc
        self.runtime.session_state.documents[str(record["id"])] = record
        try:
            self._checkpoint()
        except SessionServiceError:
            self.runtime.session_state.documents.pop(str(record["id"]), None)
            raise
        return record

    def command_status(self, command_id: str) -> dict[str, Any]:
        """Return the durable acceptance record for a client retry/query."""
        if not command_id:
            raise SessionServiceError("command_id is required")
        store = getattr(self.runtime, "autonomy_store", None)
        if store is None:
            raise SessionServiceError("durable command history is unavailable")
        try:
            return store.get_command(self._command_scope, command_id)
        except Exception as exc:
            raise SessionServiceError(str(exc)) from exc

    def summary(self) -> dict[str, Any]:
        state = self.runtime.session_state
        lifecycle_state = self.runner.state
        lifecycle = "open" if lifecycle_state in {"new", "running"} else lifecycle_state
        run_status = getattr(state, "current_run_status", None)
        agent_status = run_status() if callable(run_status) else "idle"
        execution, queue_reason = self._execution(lifecycle)
        llm = getattr(self.runtime, "llm", None)
        return {
            "session_id": state.session_id,
            "lifecycle": lifecycle,
            "execution": execution,
            **wait_fields(queue_reason),
            "queue_reason": queue_reason,
            "status": lifecycle if lifecycle != "open" else execution,
            "agent_status": agent_status,
            # Legacy API field holding the task title (label, else the first
            # request), projected from Runs rather than a writable field.
            "user_goal": self._title(state),
            "model": state.model_name,
            "work": (state.work or {}).get("id", ""),
            # Its own ones, where they are not those of the work.
            "blocks": getattr(state, "blocks", None),
            "works": [*(getattr(state, "works", None) or ()), *getattr(state, "called_works", ())],
            **effort_view(llm, state.model_name),
            "interaction_mode": state.authorization.interaction_mode,
            "permission_mode": state.authorization.permission_mode,
            "execution_mode": state.execution_mode,
            "transport": getattr(state, "llm_transport", None),
            "environment": state.environment,
            "execution_root": str(state.workspace_dir),
            "project_root": str(state.project_root or state.workspace_dir),
            "base_commit": state.base_commit,
            "base_branch": state.base_branch,
            "branch_name": state.branch_name,
            "git_branch": head_branch(state.workspace_dir),
            "request_context_tokens": getattr(state, "request_context_tokens", 0),
            "pending_interactions": len(self._interaction_snapshot()),
            "goal": goal_view(self.runtime),
            "active": lifecycle_state not in {"closing", "closed"},
        }

    def _title(self, state: Any) -> str:
        title = state.display_title() if hasattr(state, "display_title") else state.user_goal
        if title != INTERACTIVE_SESSION_LABEL:
            return title
        # Its first message still waits, for example for another session in the same directory.
        with self._lock:
            waiting = self._starting or next(iter(self._queued.values()), None)
        if not waiting:
            return title
        quoted = shown_quote(waiting["quotes"][0]) if waiting.get("quotes") else ""
        return request_title(str(waiting.get("prompt") or quoted)) or title

    def touch(self) -> None:
        """Record that someone used or looked at this session."""
        self.last_activity = time.monotonic()

    @staticmethod
    def _inherits_execution_mode(state: Any) -> bool:
        """Child sessions keep the root execution mode and cannot switch alone.

        ``agent_task_id`` is the usual marker. A parent authorization binding
        is the same relationship when the task id has not been assigned yet.
        """

        if getattr(state, "agent_task_id", None) is not None:
            return True
        authorization = getattr(state, "authorization", None)
        owner = getattr(authorization, "owner", None)
        if not callable(owner):
            return False
        root = owner()
        return getattr(root, "session_id", None) not in {None, state.session_id}

    def is_evictable(self) -> bool:
        """Idle with nothing queued, pending, or running in the background.

        Such a session is fully described by its checkpoint, so the host may
        close it to make room and reopen it later without losing anything.
        """
        return self._is_quiet() and not self._goal_going()

    def _is_quiet(self) -> bool:
        """Nothing runs or is queued right now, whatever may start later."""
        commands = self._running_commands()
        return self._is_idle() and not (commands is not None and commands.has_live())

    def is_finished(self) -> bool:
        """Like ``is_evictable``, but a server the agent started is no work left to wait for.

        Neither is a goal that goes on only when a used-up limit starts anew, which can take days.
        """
        goal = getattr(self.runtime.session_state, "goal", None)
        goal_goes_on = self._goal_going() and goal.code != "usage_limit"
        return self._is_idle() and not goal_goes_on and not self.unfinished_commands()

    def goes_on(self) -> bool:
        """Whether the session still has something to do when nobody looks at it.

        Unlike ``is_finished`` this counts a loop and a goal that waits for its limit. A server the
        agent started does not count, and ends with the session.
        """
        loops = getattr(self.runtime.services, "loop_registry", None)
        looping = loops is not None and self.runner.state in {"new", "running"} and bool(loops.list_loops())
        return looping or self._goal_going() or not self.is_finished()

    def _goal_going(self) -> bool:
        goal = getattr(self.runtime.session_state, "goal", None)
        return goal is not None and goal.going and self.runner.state in {"new", "running"}

    def may_be_woken(self) -> bool:
        """Whether something besides messages can start a turn, just after the session looks finished."""
        state = self.runtime.session_state
        tree = getattr(getattr(state, "control_plane", None), "tree", None)
        lifecycle = getattr(self.runtime, "lifecycle", None)
        return bool(state.list_commands() or (callable(tree) and tree()) or getattr(lifecycle, "loaded_hooks", ()))

    def waits_only_for_commands(self) -> bool:
        """Nothing but commands in the background can still bring this session a turn."""
        return self._is_idle() and bool(self.unfinished_commands())

    def unfinished_commands(self) -> list[str]:
        """Commands running in the background that may end by themselves."""
        commands = self._running_commands()
        return commands.unfinished() if commands is not None else []

    def background_tasks(self) -> list[dict[str, Any]]:
        """What runs besides the conversation, numbered for :meth:`stop_background`: commands, then subagents."""
        commands = self._running_commands()
        running = [{"kind": "command", **item} for item in commands.in_background()] if commands is not None else []
        tree = getattr(getattr(self.runtime.session_state, "control_plane", None), "tree", None)
        waiting = list(tree()) if callable(tree) else []
        while waiting:
            node = waiting.pop(0)
            waiting.extend(node.get("children") or ())
            if node["status"] not in TERMINAL_AGENT_TASK_STATUSES:
                running.append({
                    "kind": "agent", "id": node["id"], "name": node.get("title") or node["task"],
                    "started_at": node.get("started_at"), "ports": [],
                })
        return [{"number": number, **item} for number, item in enumerate(running, 1)]

    def stop_background(self, task_id: str) -> dict[str, Any]:
        """Stop one of :meth:`background_tasks` on behalf of the person."""
        task = next((item for item in self.background_tasks() if item["id"] == task_id), None)
        if task is None:
            return {"stopped": False}
        if task["kind"] == "agent":
            self.cancel_subagent(task_id)
            return {"stopped": True}
        view = self._running_commands().terminate(task_id, STOPPED_BY_USER)
        return {"stopped": bool(view["terminal"])}

    def _running_commands(self) -> Any:
        """The command service, or None for a session that has ended."""
        if self.runner.state not in {"new", "running"}:
            return None
        return getattr(getattr(self.runtime, "runtime_resources", None), "commands", None)

    def _is_idle(self) -> bool:
        """Idle as far as turns, messages and subagents go; commands are not looked at."""
        if self.runner.state not in {"new", "running"}:
            return True
        if self._execution("open")[0] != "idle":
            return False
        with self._lock:
            if self._queued or self._active_command:
                return False
        plane = getattr(self.runtime.session_state, "control_plane", None)
        live_tasks = getattr(plane, "has_live_tasks", None)
        if callable(live_tasks) and live_tasks():
            return False
        return True

    def _execution(self, lifecycle: str) -> tuple[str, str | None]:
        if lifecycle != "open":
            return "idle", None
        reason = self._directory_wait()
        if reason:
            return "queued", reason
        if self._interaction_snapshot():
            return "waiting_for_input", "waiting for permission or a reply"
        if not self.runtime.agent_idle.is_set():
            if self.runtime.cancellation_event.is_set():
                return "cancelling", "stopping the current turn"
            return "running", None
        return "idle", None

    @property
    def busy(self) -> bool:
        """Whether a message is being worked on or waits for its turn."""
        with self._lock:
            return not self.runtime.agent_idle.is_set() or bool(self._active_command) or bool(self._queued)

    def relabel(self, label: str) -> dict[str, Any]:
        self.runtime.session_state.session_label = label
        self.persist()
        return self.summary()

    def persist(self) -> None:
        """Save the session checkpoint. Adapters do not touch the store."""

        self._checkpoint()

    def list_saved_sessions(self, limit: int = 12) -> list[dict[str, Any]]:
        store = getattr(self.runtime, "checkpoint_store", None)
        if store is None:
            return []
        return list(store.list_recent_sessions(limit=limit))

    def history(self) -> list[dict[str, Any]]:
        state = self.runtime.session_state
        turn_ids, run_ids = seed_ids(state)
        return project_history(state, turn_ids, run_ids)

    def rejoin(self, attach: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        """What to draw for a session that may be working: past turns, the one in progress, the queue.

        ``attach`` gets the same view and starts listening. No event can fall
        between the two, so nothing is missing or shown twice.
        """

        def build(_seq: int, _stream: str) -> dict[str, Any]:
            state = self.runtime.session_state
            active = self.publisher.display.view()["active_turn"]
            starting = [self._starting] if self._starting is not None and active is None else []
            view = {
                "history": project_history(state, *(seed_ids(state) if active is None else self._settled)),
                "active_turn": active,
                "queued": [*starting, *self.queued_messages()],
            }
            attach(view)
            return view

        self.touch()
        return self.capture(build)

    def view(self) -> dict[str, Any]:
        """Stable status snapshot for a terminal or browser status line."""

        state = self.runtime.session_state
        summary = self.summary()
        drafts = getattr(self.runtime, "draft_attachments", None)
        pending = drafts.summaries() if drafts is not None else []
        limit = getattr(self.runtime.llm, "context_limit", None)
        return {
            **summary,
            "resumed": bool(getattr(self.runtime, "resumed", False)),
            "run_status": state.current_run_status() if hasattr(state, "current_run_status") else "",
            "context_tokens": context_used(state),
            "context_limit": limit,
            "background_commands": len(commands.in_background()) if (commands := self._running_commands()) is not None else 0,
            "workspace_dir": str(getattr(state, "workspace_dir", "") or ""),
            "plan_brief": plan_brief(state),
            "plan_steps": plan_steps(state),
            "staged_references": self.staged_references(),
            "draft_attachments": [
                {
                    "filename": record.filename,
                    "width": record.width,
                    "height": record.height,
                }
                for record in pending
            ],
        }

    def capture(self, build: Callable[[int, str], Any]) -> Any:
        """``EventPublisher.capture`` for a ``build`` that reads this service.

        Commands publish while holding the session lock, so that lock always
        comes before the publisher's. Taking them the other way round here
        would deadlock with, for example, a permission change.
        """
        with self._lock:
            return self.publisher.capture(build)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            waiting = self._waiting_message()
            queued = [*([waiting] if waiting else []), *self.queued_messages()]
            active_command = self._active_command
        run = getattr(self.runtime.session_state, "active_run", lambda: None)()
        active_run = None
        if run is not None and run.status not in TERMINAL_RUN_STATUSES:
            active_run = {
                "run_id": run.run_id, "source": run.source, "goal": run.goal,
                "status": run.status, "step_ids": list(run.step_ids),
                "usage": dict(run.usage), "tools": [
                    {"call_id": item.call.id, "tool_name": item.call.name, "status": item.status,
                     "result": item.result.to_dict() if item.result else None}
                    for item in self.runtime.session_state.tool_executions.values()
                    if item.run_id == run.run_id
                ],
            }
        return {
            "session": self.summary(),
            "queued_commands": queued,
            "queue_depth": len(queued),
            "active_command_id": active_command,
            "active_run": active_run,
            "pending_interactions": self._interaction_snapshot(),
            "models": list(self.model_choices()),
        }

    def model_choices(self) -> tuple[str, ...]:
        """What the model picker offers now; the current model is not added when it cannot be used."""
        choose = getattr(self.runtime, "model_choices", None)
        if callable(choose):
            return tuple(choose())
        # Test doubles of the runtime may carry neither choices nor settings.
        settings = getattr(self.runtime, "settings", None)
        return available_models("", settings.llm.models if settings is not None else ())

    def subagent_timeline(self, task_id: str) -> dict[str, Any]:
        """What one subagent did, read live while it runs; for its card and side view."""
        view = project_subagent_timeline(self.runtime.session_state, task_id)
        if view is None:
            raise SessionServiceError(f"no transcript kept for subagent {task_id}")
        return view

    def cancel_subagent(self, task_id: str) -> dict[str, Any]:
        """Ask one subagent, and any it started, to stop; the parent hears it as a cancelled delegation."""
        plane = self.runtime.session_state.control_plane
        if self._require_subagent(task_id).status not in TERMINAL_AGENT_TASK_STATUSES:
            plane.request_cancel(task_id, "Stopped by the user")
        record = plane.get(task_id)
        return {"task_id": task_id, "status": record.status, "cancel_requested": record.cancel_requested}

    def message_subagent(self, task_id: str, text: str) -> dict[str, Any]:
        """Tell one subagent something directly. One that has ended goes on; the parent hears of both when it ends."""
        self._require_accepting_input()
        self.touch()
        cleaned = text.strip()
        if not cleaned:
            raise SessionServiceError("a message is required")
        if len(cleaned) > MAX_AGENT_MESSAGE:
            raise coded(
                SessionServiceError("the message is too long for a subagent"), "error.agent_message_long", limit=MAX_AGENT_MESSAGE,
            )
        self._require_subagent(task_id)
        said = self.runtime.agent.message_subagent(
            task_id, cleaned, coordinator=getattr(self.runtime, "directory_coordinator", None),
        )
        if not said.ok:
            raise SessionServiceError(said.err)
        self._checkpoint()
        return {"task_id": task_id, "status": self._require_subagent(task_id).status}

    def merge_subagent(self, task_id: str, *, mark_conflicts: bool = False) -> dict[str, Any]:
        """Bring the changes of a subagent's own directory into this one; a conflict changes nothing unless asked to."""
        self._require_accepting_input()
        self.touch()
        record = self._require_subagent(task_id)
        if record.status not in TERMINAL_AGENT_TASK_STATUSES:
            raise coded(SessionServiceError("the subagent is still working"), "error.agent_still_working")
        if not record.worktree:
            raise coded(SessionServiceError("this subagent has nothing to merge"), "error.agent_nothing_to_merge")
        session = self.runtime.session_state
        try:
            with change_operation(self):
                outcome = merge_child(
                    self.runtime.agent.executor.capabilities.delegation, record, SessionChangeJournal(session),
                    call_id=f"merge:{task_id}", mark_conflicts=mark_conflicts,
                )
        except (WorktreeError, ChangeBusyError) as exc:
            raise SessionServiceError(str(exc)) from exc
        if outcome.applied:
            self._checkpoint()
            self.publisher.publish("task.updated", task_event(self._require_subagent(task_id)))
        return {
            "task_id": task_id, "applied": outcome.applied, "merged_files": list(outcome.merged),
            "conflicts": [{"file": item.path, "kind": item.kind, "marked": item.marked} for item in outcome.conflicts],
        }

    def _require_subagent(self, task_id: str) -> AgentTaskRecord:
        try:
            return self.runtime.session_state.control_plane.get(task_id)
        except AgentControlError as exc:
            raise SessionServiceError(f"no such subagent: {task_id}") from exc

    def activity(self) -> dict[str, Any]:
        """Canonical execution projection for every interface.

        Display widgets may fold or scroll this. They do not invent the status.
        """

        from ..workspace.timeline import (
            project_accessed_files,
            project_subagents,
            project_timeline,
        )

        snap = self.snapshot()
        state = self.runtime.session_state
        snap["timeline"] = project_timeline(state, snap["pending_interactions"])
        snap["active_turn_start"] = state.active_turn_start_message_index
        snap["subagents"] = project_subagents(state)
        snap["accessed_files"] = project_accessed_files(state)
        snap["plan"] = plan_brief(state)
        snap["staged_references"] = self.staged_references()
        return snap

    def close(self, *, wait_timeout: float | None = None) -> bool:
        if self.runner.state == "closed":
            return True
        agent = getattr(self.runtime, "agent", None)
        if agent is not None and not self.runtime.cancellation_event.is_set():
            agent.closing = True
        self.runtime.cancellation_event.set()
        self._cancel_interactions(close=True)
        # A close is not a request to run the rest of a now-detached queue.
        # Events remain in FIFO order, but are rejected by _consume before they
        # reach Agent; this lets the worker observe its EXIT event safely.
        # When another process has this session open, it goes on with them.
        with self._lock:
            (self._handed_over if self.callers() else self._cancelled).update(self._queued)
        self.runner.request_close()
        return self.runner.join(wait_timeout)

    def _interaction_snapshot(self) -> list[dict[str, Any]]:
        snapshot = getattr(self.interactions, "snapshot", None)
        return list(snapshot()) if callable(snapshot) else []

    def _cancel_interactions(self, *, close: bool) -> None:
        if self.interactions is None:
            return
        method = getattr(self.interactions, "close" if close else "cancel_pending", None)
        if callable(method):
            method()

    def _consume(self, event_type: str, payload: object) -> bool:
        self.last_activity = time.monotonic()
        shell = event_type == "USER_INPUT" and isinstance(payload, dict) and bool(payload.get("shell"))
        command_id = (
            str(payload.get("command_id", ""))
            if event_type == "USER_INPUT" and isinstance(payload, dict)
            else ""
        )
        if command_id:
            with self._lock:
                if command_id in self._absorbed:
                    # Already delivered into an earlier turn.
                    self._absorbed.discard(command_id)
                    return False
                if command_id in self._handed_over:
                    return False  # still queued in the store
                item = self._queued.pop(command_id, None)
                cancelled = command_id in self._cancelled
                self._cancelled.discard(command_id)
                if not cancelled:
                    self._active_command = command_id
                    self._starting = {"command_id": command_id, **item} if item else None
                    self._settled = seed_ids(self.runtime.session_state)
                    self._active_attachment_ids = {
                        str(attachment["id"])
                        for attachment in ((item or {}).get("attachments") or [])
                        if isinstance(attachment, dict) and attachment.get("id")
                    }
            if cancelled:
                store = getattr(self.runtime, "autonomy_store", None)
                if store is not None:
                    store.cancel_command(
                        self._command_scope, command_id, reason="queued instruction cancelled before start"
                    )
                self.publisher.publish(
                    "command.rejected",
                    {"command_id": command_id, "command": "turn.submit", "reason": "queued instruction cancelled before start"},
                )
                return False
        owns_command = False
        try:
            if command_id:
                store = getattr(self.runtime, "autonomy_store", None)
                if store is not None:
                    if store.claim_command(self._command_scope, command_id, self._consumer_id) is None:
                        return False
                    # The person's own command has effects at once, so a crash must not run it again.
                    if shell and not store.start_command(self._command_scope, command_id, self._consumer_id, run_id=""):
                        return False
                owns_command = True
                if shell:
                    with self._lock:
                        self._starting = None
            stop = self._event_processor(self.runtime, event_type, payload)
            if command_id:
                try:
                    store = getattr(self.runtime, "autonomy_store", None)
                    if store is not None:
                        run = None if shell else getattr(self.runtime.session_state, "active_run", lambda: None)()
                        result = {
                            "run_id": getattr(run, "run_id", ""),
                            "run_status": getattr(run, "status", "completed"),
                        }
                        stopped = self.runtime.cancellation_event.is_set() and result["run_status"] != "interrupted"
                        status = "cancelled" if stopped else (
                            "completed" if result["run_status"] == "completed" else "failed"
                        )
                        store.complete_command(self._command_scope, command_id, result, status=status)
                except Exception:
                    logger.warning("could not persist command completion", exc_info=True)
                if not stop and not shell:
                    self._schedule_title()
            return stop
        except Exception as exc:
            if owns_command:
                store = getattr(self.runtime, "autonomy_store", None)
                if store is not None:
                    try:
                        store.complete_command(
                            self._command_scope, command_id, {"error": str(exc)}, status="failed"
                        )
                    except Exception:
                        logger.warning("could not persist command failure", exc_info=True)
            raise
        finally:
            if command_id:
                with self._lock:
                    if self._active_command == command_id:
                        self._active_command = None
                        self._starting = None
                        self._active_attachment_ids = set()

    def _schedule_title(self) -> None:
        """Name an unlabeled session once, off the worker thread."""
        state = self.runtime.session_state
        llm = getattr(self.runtime, "title_llm", None)
        if self._title_attempted or llm is None or not callable(llm):
            return
        if getattr(state, "agent_task_id", None) is not None or not is_unlabeled(state):
            return
        request = without_notes(first_user_request(state))
        if not request:
            return
        self._title_attempted = True
        # The first turn of a goal is only its first part.
        reply = "" if getattr(state, "goal", None) is not None else _last_assistant_text(state)
        threading.Thread(
            target=self._write_title,
            args=(llm, request, reply),
            name=f"session-title-{self.session_id}",
            daemon=True,
        ).start()

    def _write_title(self, llm: Any, request: str, reply: str) -> None:
        try:
            title = generate_title(llm, request, reply)
        except Exception:
            logger.debug("session title generation failed", exc_info=True)
            return
        if not title:
            return
        state = self.runtime.session_state
        with self._lock:
            # A rename that landed while the model was answering wins.
            if self.closed or not is_unlabeled(state):
                return
            state.session_label = title
        try:
            self._checkpoint()
        except SessionServiceError:
            logger.warning("could not persist generated session title", exc_info=True)

    @property
    def _event_processor(self) -> EventProcessor:
        # Stored on the runner closure through this property to keep tests able
        # to inject a fake processor without exposing UI implementation details.
        return self.__dict__["_processor"]

    @_event_processor.setter
    def _event_processor(self, value: EventProcessor) -> None:
        self.__dict__["_processor"] = value
