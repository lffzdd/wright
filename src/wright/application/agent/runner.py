import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...common.errors import storage_failure
from ...core.logger import get_logger
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.gateway.request_log import RequestLog
from ...domain.gateway.skills import ISkillCatalog
from ...domain.model.attachment import (
    MAX_ATTACHMENTS_PER_TURN,
    MAX_TOTAL_ATTACHMENT_BYTES,
)
from ...domain.model.llm import UsageRecord
from ...domain.model.llm.events import (
    ContentDone,
)
from ...domain.model.llm.model_errors import (
    describe_model_error,
    model_error_display,
)
from ...domain.model.session import BACKGROUND_NOTICE_SOURCE, Session
from ...domain.model.session.quotes import shown_quote
from ...domain.model.tool import ToolResult
from ...domain.model.tool_names import MESSAGE_AGENT
from ...domain.policy.verifier import Verifier
from ..execution.services import RuntimeServices
from ..memory import MemoryManager
from ..session_runtime.events import SessionEvents
from ..session_runtime.live_resources import RuntimeResources
from ..tool_execution.capabilities import (
    CapabilityAssembly,
    assemble_tool_capabilities,
)
from .components import AgentComponents, PreparedTools, ToolSource
from .context import ContextBudgetExceeded
from .interjections import InterjectionInbox, deliver_interjections
from .model_turn import ModelTurnRunner
from .parse import TurnAbort, parse_turn, rename_call
from .prompt import AgentPromptManager
from .run_events import AgentRunEvents, append_hook_context
from .system_prompt import describe_environment, render_system_prompt
from .turns import (
    RetryCounters,
    TurnControl,
    handle_final_turn,
    handle_invalid_turn,
    handle_tool_calls_turn,
)
from .usage import AgentUsageTracker

if TYPE_CHECKING:
    from ...domain.gateway.session_repository import SessionRepository

logger = get_logger(__name__)


def _event_message(event: dict) -> str:
    """An internal event as the model reads it: clearly typed data, not words of the person."""
    try:
        content = json.dumps({"runtime_event": event}, ensure_ascii=False, default=repr)
    except Exception as exc:
        raise ValueError(f"runtime event cannot be serialized: {exc}") from exc
    if len(content) <= 12_000:
        return content
    # Which task it is about must survive: it shows later that the model was told.
    task = event.get("task") if isinstance(event.get("task"), dict) else {}
    known = {name: task[name] for name in ("command_id", "agent_task_id", "status", "description") if name in task}
    return json.dumps({
        "runtime_event": {
            "type": str(event.get("type") or "unknown")[:200],
            **({"task": known} if known else {}),
            "truncated": True,
            "preview": content[:8_000],
        }
    }, ensure_ascii=False)


class Agent:
    def __init__(
        self,
        llm: ILLMProvider,
        session_state: Session,
        events: SessionEvents,
        prepared: PreparedTools,
        assembly: CapabilityAssembly,
        *,
        components: AgentComponents,
        max_consecutive_invalid: int = 3,
        memory: MemoryManager | None = None,
        verifier: Verifier | None = None,
        max_verification_retries: int = 3,
        checkpoint_store: "SessionRepository | None" = None,
        usage_observer: Callable[[UsageRecord], None] | None = None,
        lifecycle=None,
        skills: ISkillCatalog | None = None,
        services: RuntimeServices | None = None,
        runtime_resources: RuntimeResources | None = None,
        execution_journal=None,
        execution_journal_factory=None,
        on_run_started: Callable[[str], None] | None = None,
        expose_scheduling: bool = False,
        role_instruction: str = "",
        project_instructions: str = "",
        read_instructions: Callable[[Path], str] | None = None,
        request_log: RequestLog | None = None,
        summary_at: float | None = None,
        tool_source: ToolSource | None = None,
        agent_type: str = "",
    ):
        self.llm = llm
        self.session_state = session_state
        self.ui = events
        self.services = services
        self._execution_journal_factory = execution_journal_factory
        self.runtime_resources = assembly.runtime_resources or runtime_resources
        if self.runtime_resources is None:
            self.runtime_resources = RuntimeResources(session_state.session_id)
        self._expose_scheduling = expose_scheduling
        # 长期记忆协作者:只主 Agent 注入,子 Agent 传 None(保持纯净隔离上下文)。
        # Agent 只在主循环里喊它三声:构造时取指令、每轮注入召回、收口后提取落盘。
        # A session can switch it off and on, so what it was given is kept.
        self._given_memory = memory
        self.memory = memory if prepared.memory else None
        self.skills = skills
        self.verifier = verifier
        self.max_verification_retries = max_verification_retries
        self.checkpoint_store = checkpoint_store
        self.last_checkpoint_error: Exception | None = None
        self.last_error: str = ""
        # Set when Wright is stopping, so an unfinished run is not called cancelled.
        self.closing = False
        # The session service sets this so messages sent mid-turn reach the model.
        self.interjection_inbox: InterjectionInbox | None = None
        self.ended_meanwhile: Callable[[], list[dict]] | None = None
        self._usage_observer = usage_observer
        self._execution_journal = execution_journal
        if memory is not None:
            memory.usage_observer = self._record_auxiliary_usage
            bind_project = getattr(memory, "bind_project", None)
            if callable(bind_project):
                bind_project(self.session_state.project_root)
            self._recover_pending_episodes()
        self.lifecycle = lifecycle
        self._run_events = AgentRunEvents(
            session_state, lifecycle=lifecycle, journal=execution_journal, agent_type=agent_type,
        )
        self._memory_finalized_turns: set[str] = set()
        if max_verification_retries < 1:
            raise ValueError("max_verification_retries must be >= 1")
        self.on_run_started = on_run_started
        self.max_consecutive_invalid = max_consecutive_invalid
        self.profile = prepared.profile
        self.capabilities = prepared.capabilities
        self._prepared = prepared
        self._schema_tools = prepared.tools
        self._tool_source = tool_source

        self.cancellation = components.cancellation
        self.context_builder = components.context_builder
        self.compactor = self.context_builder.compactor
        self.tool_dispatcher = components.tool_dispatcher
        self.tool_dispatcher.message_check = self._message_waiting
        self.executor = self.tool_dispatcher

        self._usage_tracker = AgentUsageTracker(
            session_state,
            events,
            usage_observer=usage_observer,
            has_live_agent_tasks=self._has_live_agent_tasks,
        )
        self._project_instructions = project_instructions
        self._read_instructions = read_instructions
        # Captured once: a prompt prefix that changes mid-session loses the provider's cache.
        permissions = self.tool_dispatcher.permissions
        environment = describe_environment(
            session_state.workspace_dir, temporary=permissions.temporary_folder(session_state),
            folders=permissions.added_folders(session_state),
        )
        self._role_instruction, self._environment = role_instruction, environment
        self._prompt_manager = AgentPromptManager(
            session_state,
            skills=skills,
            schema_tools=self._schema_tools,
            tool_source=tool_source,
        )
        self._model_turn = ModelTurnRunner(
            llm,
            session_state,
            events,
            memory=self.memory,
            context_builder=self.context_builder,
            prompt_manager=self._prompt_manager,
            tool_schemas=prepared.schemas,
            tool_names=prepared.names,
            # The stored system prompt may predate this agent's tools or memory.
            render_system_prompt=lambda: self.render_prompt(self._prepared),
            emit_lifecycle=self._run_events.emit,
            is_cancelled=self._is_cancelled,
            record_auxiliary_usage=self._record_auxiliary_usage,
            request_log=request_log,
            summary_at=summary_at,
            save_partial_reply=self._save_partial_reply if session_state.agent_task_id is None else None,
        )

        self.tool_dispatcher.last_request = lambda: self._model_turn.last_request

    @property
    def context_limit(self) -> int | None:
        return self.llm.context_limit

    @property
    def tool_schemas(self) -> list[dict]:
        return self._model_turn.tool_schemas

    def preview_context(self, *, detail: bool = False) -> dict:
        return self._model_turn.preview_context(detail=detail)

    def request_context(self) -> dict:
        return self._model_turn.request_context()

    @property
    def _tool_names(self) -> dict[str, str]:
        return self._model_turn._tool_names

    @property
    def messages(self) -> Sequence[dict]:
        return self.session_state.messages

    @property
    def request_log(self) -> RequestLog | None:
        return self._model_turn.request_log

    def recorded_request(self, request_id: str) -> dict | None:
        return self._model_turn.recorded_request(request_id)

    def compact(self, instructions: str = "") -> dict:
        """Summarize the conversation now; see ``ModelTurnRunner.compact``."""
        result = self._model_turn.compact(instructions, trigger="manual")
        self._checkpoint()
        return result

    @property
    def project_instructions(self) -> str:
        return self._project_instructions

    @property
    def tool_lookup(self) -> str:
        return self._model_turn.tool_lookup

    def render_prompt(self, prepared: PreparedTools) -> str:
        """The system prompt with these tools."""
        return render_system_prompt(
            prepared, self._given_memory if prepared.memory else None, self._role_instruction, self._project_instructions,
            environment=self._environment, skill_catalog=self._prompt_manager.skill_catalog_section(prepared.tools),
            lookup=bool(self.tool_lookup),
        )

    def refresh_tools(self, *, new_turn: bool = True) -> None:
        """Take up tools that changed since the last request. Never during one."""
        prepared = self._tool_source.changed(new_turn=new_turn) if self._tool_source is not None else None
        if prepared is None:
            return
        self._prepared = prepared
        self.profile, self.capabilities = prepared.profile, prepared.capabilities
        self.memory = self._model_turn.memory = self._given_memory if prepared.memory else None
        self._schema_tools = self._prompt_manager.schema_tools = prepared.tools
        self._model_turn.take_schemas()
        self.tool_dispatcher.replace_tools(prepared.tools, prepared.capabilities)

    def _run_turn(
        self,
        reminders: Sequence[dict] = (),
    ) -> tuple[ContentDone, UsageRecord | None]:
        return self._model_turn.run(reminders)

    def _ephemeral_reminders(self) -> list[dict]:
        return self._prompt_manager.ephemeral_reminders()

    def _record_auxiliary_usage(self, usage: UsageRecord) -> None:
        self._usage_tracker.record_auxiliary_usage(usage)

    def _render_usage_summary(self) -> None:
        self._usage_tracker.render_usage_summary()

    def _record_usage_for_turn(
        self,
        turn_record,
        usage_record: UsageRecord,
    ) -> None:
        self._usage_tracker.record_usage_for_turn(
            turn_record, usage_record
        )

    def _notify_usage(self, usage_record: UsageRecord) -> None:
        self._usage_tracker.notify_usage(usage_record)

    def _bind_executor_run(self) -> None:
        """Reassemble tool capabilities after the active Run is known."""
        assembly = assemble_tool_capabilities(
            self.session_state,
            self.services,
            self.runtime_resources,
            workspace_dir=self.session_state.workspace_dir,
            cwd_provider=self.session_state.get_cwd,
            execution_backend=self.executor.backend,
            execution_journal_factory=self._execution_journal_factory,
            expose_scheduling=self._expose_scheduling,
            permissions=self.executor.permissions,
            read_instructions=self._read_instructions,
        )
        self.executor.bind_run(
            assembly,
        )

    def _is_cancelled(self) -> bool:
        return self.cancellation.is_cancelled()

    def _run_with_cancellation(
        self,
        max_steps: int,
        *,
        cancellation_check: Callable[[], bool] | None,
        record_memory: bool,
    ) -> str | None:
        with self.cancellation.bind_run(cancellation_check):
            return self._run_loop(max_steps, record_memory=record_memory)

    def _stop_if_cancelled(self, *, record_memory: bool = True) -> bool:
        if not self._is_cancelled():
            return False
        # Wright going away is not the person's decision; the next start says so.
        if self.closing and self.session_state.current_run_status() != "cancelling":
            status, reason = "interrupted", "Wright stopped before this run finished"
            self.session_state.mark_interrupted(error=reason)
        else:
            status, reason = "cancelled", "agent cancellation requested"
            self.session_state.mark_cancelled()
        active_run = self.session_state.active_run()
        if active_run is not None:
            self.runtime_resources.responses.finish_response(active_run.run_id)
        if record_memory:
            self._finalize_memory(None, extract_semantic=False)
        self._checkpoint()
        self._run_events.agent_stop(status, reason=reason)
        return True

    def run(
        self,
        prompt: str,
        max_steps: int | None = None,
        *,
        cancellation_check: Callable[[], bool] | None = None,
        attachment_ids: Sequence[str] = (),
        quotes: Sequence[dict[str, Any]] = (),
        blocks: dict[str, Any] | None = None,
    ) -> str | None:
        """执行新任务。``blocks`` 见 ``block_marks``，只记在这条消息上，不发给模型。"""
        self.last_error = ""
        max_steps = self.session_state.max_steps if max_steps is None else max_steps
        if self.profile.max_steps is not None:
            max_steps = min(max_steps, self.profile.max_steps)
        if max_steps <= 0:
            raise ValueError("max_steps must be > 0")
        self.session_state.max_steps = max_steps
        # 首轮允许装配层预置。后续 run() 清掉已完成的计划，未完成的带到新一轮，
        # 由模型按用户的新消息决定继续还是替换；continue_run() 保持原状。
        if self.session_state.turns:
            self.session_state.plan_manager.begin_turn()
        # 重置上一轮的终态,使 status 始终反映"当前这轮"(多轮 REPL 下尤其需要)。
        attachment_ids = tuple(attachment_ids)
        records = self.session_state.attachment_records(attachment_ids)
        if len(records) > MAX_ATTACHMENTS_PER_TURN:
            raise ValueError("a turn may include at most 10 images")
        if sum(record.size for record in records) > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError("turn attachments exceed 50 MiB limit")
        if not prompt.strip() and not records and not quotes:
            raise ValueError("a user message needs text or an attachment")
        turn_goal = prompt or (shown_quote(quotes[0]) if quotes else f"[{len(records)} attached image(s)]")
        self.session_state.begin_user_turn(turn_goal)
        self._bind_executor_run()
        active_run = self.session_state.active_run()
        if active_run is not None:
            self.runtime_resources.responses.begin_response(active_run.run_id)
            active_run.model_config = {
                "model": str(getattr(self.llm, "model", "")),
                "transport": str(getattr(self.llm, "transport_name", "")),
            }
            bind_journal = getattr(self._execution_journal, "bind_run", None)
            if callable(bind_journal):
                bind_journal(active_run.run_id)
            if self.on_run_started is not None:
                self.on_run_started(active_run.run_id)
        prompt_decision = None
        if self.session_state.agent_task_id is None:
            prompt_decision = self._run_events.emit(
                "user_prompt_submit", {
                    "prompt": prompt,
                    "attachments": [record.to_dict() for record in records],
                    **({"quotes": list(quotes)} if quotes else {}),
                }
            )
            if prompt_decision is not None and prompt_decision.decision == "deny":
                self.session_state.mark_failed(
                    error=f"A lifecycle hook rejected the request: {prompt_decision.reason}",
                    code="error.hook_rejected", params={"reason": str(prompt_decision.reason)},
                )
                self._checkpoint()
                self._run_events.agent_stop("failed", reason=prompt_decision.reason)
                return None
        talked_at = self.session_state.talked_at
        self.session_state.append_user_message(prompt, attachment_ids, quotes=quotes, blocks=blocks)
        self._model_turn.lighten_after_pause(talked_at)
        self._run_events.record(
            "user_input",
            {
                "session_run_id": active_run.run_id if active_run is not None else "",
                "prompt": prompt,
                "attachment_ids": list(attachment_ids),
                **({"quotes": list(quotes)} if quotes else {}),
            },
            event_key=f"user:{active_run.run_id}" if active_run is not None else "",
        )
        if prompt_decision is not None and prompt_decision.additional_context:
            append_hook_context(self.session_state, prompt_decision.additional_context)

        # Recall is projected onto the current user turn only. It is not appended
        # to the transcript, so later turns do not accumulate old recall blocks.
        self._recover_pending_episodes()
        self._checkpoint()
        self._run_events.agent_start(turn_goal)

        return self._run_with_cancellation(
            max_steps,
            cancellation_check=cancellation_check,
            record_memory=True,
        )

    def run_runtime_event(
        self, event: dict, max_steps: int | None = None,
    ) -> str | None:
        try:
            return self._run_runtime_event(event, max_steps)
        finally:
            self._render_usage_summary()
            self._checkpoint()

    def _run_runtime_event(
        self,
        event: dict,
        max_steps: int | None = None,
    ) -> str | None:
        """Let root react to an internal event without forging a user turn.

        The current user goal, plan, evidence boundary, root-turn identity and
        episode-memory boundary stay intact. The event is still model-visible
        as a clearly typed data message and receives its own lifecycle trace.
        """
        if self.session_state.agent_task_id is not None:
            raise ValueError("only the root agent can handle runtime events")
        budget = self.session_state.max_steps if max_steps is None else max_steps
        if budget <= 0:
            raise ValueError("max_steps must be > 0")
        content = _event_message(event)
        active_run = self.session_state.active_run()
        if active_run is None:
            # A loop can come due before anyone sent a message.
            loop = event.get("loop") if isinstance(event.get("loop"), dict) else {}
            active_run = self.session_state.begin_run(
                str(loop.get("prompt") or event.get("type") or "runtime_event"), source="runtime_event"
            )
        elif active_run.status in {"completed", "failed", "cancelled", "interrupted"}:
            active_run = self.session_state.begin_continuation_run(
                str(event.get("type") or "runtime_event"), source="runtime_event"
            )
        self._bind_executor_run()
        self.runtime_resources.responses.begin_response(active_run.run_id)
        self._run_events.emit("runtime_event", event)
        talked_at = self.session_state.talked_at
        self.session_state.append_message(
            {"role": "user", "content": content}, source="runtime_event"
        )
        self._model_turn.lighten_after_pause(talked_at)
        self._checkpoint()
        self._run_events.agent_start(
            str(event.get("type") or "runtime_event"), source="runtime_event"
        )
        result = self._run_loop(budget, record_memory=False, render_summary=False)
        task = event.get("task") if isinstance(event.get("task"), dict) else {}
        event_root_turn_id = str(task.get("root_turn_id") or "")
        current_turn_id = self.session_state.agent_root_turn_id
        settle_previous = (
            getattr(self.memory, "settle_previous_turn", None)
            if self.memory is not None else None
        )
        if (
            callable(settle_previous)
            and event_root_turn_id
            and event_root_turn_id != current_turn_id
        ):
            settle_previous(
                self.session_state,
                root_turn_id=event_root_turn_id,
                task=task,
            )
            self._checkpoint()
        elif (
            self.memory is not None
            and result is not None
            and current_turn_id  # without a request there is nothing to remember
            and (not event_root_turn_id or event_root_turn_id == current_turn_id)
            and current_turn_id not in self._memory_finalized_turns
        ):
            self._finalize_memory(result, extract_semantic=True)
            self._checkpoint()
        return result

    def continue_run(
        self,
        max_steps: int | None = None,
        *,
        cancellation_check: Callable[[], bool] | None = None,
    ) -> str | None:
        """Continue a running session loaded from a checkpoint.

        This is intentionally separate from ask_user: human interaction remains
        synchronous inside the permission layer and has no pause/resume state.
        """
        if self.session_state.current_run_status() != "running":
            raise ValueError(
                "only a running run can be continued; current status is "
                f"{self.session_state.current_run_status()}"
            )
        # A checkpoint may have been copied while an older writer still showed
        # status=running.  The commit ledger is authoritative: never call the
        # model again for a turn whose final result was already committed.
        if self.session_state.is_turn_committed():
            self.session_state.mark_completed()
            self._checkpoint()
            for turn in reversed(self.session_state.turns):
                answer = turn.parsed.get("final_answer")
                if answer is not None:
                    return str(answer)
            return None
        budget = self.session_state.max_steps if max_steps is None else max_steps
        if budget <= 0:
            raise ValueError("max_steps must be > 0")
        if (
            self.session_state.agent_task_id is None
            and not self.session_state.agent_root_turn_id
        ):
            # 兼容第三阶段之前生成、尚未带控制面 turn id 的 running checkpoint。
            self.session_state.agent_root_turn_id = (
                f"{self.session_state.session_id}:"
                f"{self.session_state.active_turn_start_message_index}"
            )
        self._bind_executor_run()
        self._recover_pending_episodes()
        self._checkpoint()
        self._run_events.agent_start(self.session_state.current_goal(), resumed=True)
        return self._run_with_cancellation(
            budget,
            cancellation_check=cancellation_check,
            record_memory=True,
        )

    def attach_root_checkpoint(self) -> None:
        """Subscribe the control plane to this agent's checkpoint writer."""
        if self.checkpoint_store is None or self.session_state.agent_task_id is not None:
            return
        self.session_state.control_plane.set_on_change(self._checkpoint)

    def _checkpoint(self) -> None:
        if self.checkpoint_store is None:
            return
        try:
            self.checkpoint_store.save(self.session_state)
            self.last_checkpoint_error = None
        except Exception as exc:
            # Persistence is a reliability sidecar: surface the failure for
            # callers/tests, but do not destroy an otherwise valid agent turn.
            repeated = self.last_checkpoint_error is not None
            self.last_checkpoint_error = exc
            if not repeated:  # every step saves; one notice covers a disk that stays full
                self.ui.on_checkpoint_error(storage_failure(exc))

    def _save_partial_reply(self, text: str) -> None:
        if self.checkpoint_store is not None:
            self.checkpoint_store.save_partial_reply(self.session_state, text)

    def checkpoint(self) -> None:
        """Persist process-local orchestration fields changed outside Agent."""
        self._checkpoint()

    def _recover_pending_episodes(self) -> None:
        recover = getattr(self.memory, "recover_pending", None)
        if self.memory is None or not callable(recover):
            return
        before = list(self.session_state.pending_episode_finalizes)
        recover(self.session_state)
        if self.session_state.pending_episode_finalizes != before:
            self._checkpoint()

    def _finalize_memory(
        self,
        final_answer: str | None,
        *,
        extract_semantic: bool,
        termination_reason: str | None = None,
    ) -> None:
        if self.memory is not None:
            outcome = self.memory.finalize_turn(
                self.session_state,
                final_answer,
                extract_semantic=extract_semantic,
                termination_reason=termination_reason,
            )
            if outcome.get("episode_id") is not None:
                self._memory_finalized_turns.add(
                    self.session_state.agent_root_turn_id
                )

    def message_subagent(self, task_id: str, text: str, *, coordinator: Any = None) -> ToolResult:
        """What the user tells a subagent directly. One that has ended goes on, whatever this agent does meanwhile."""
        tool = self.executor.tool_registry.get(MESSAGE_AGENT)
        if tool is None:
            return ToolResult.fail("Subagents cannot be told more: message_agent is turned off")
        # A turn that was stopped does not stop what the user asks for now.
        runtime = replace(
            self.executor.runtime, tool_name=MESSAGE_AGENT, tool_call_id="", cancellation_check=None, cancellation_reason=None,
        )
        return tool.call({"agent_task_id": task_id, "message": text}, runtime, by_user=True, coordinator=coordinator)

    def _message_waiting(self) -> bool:
        inbox = self.interjection_inbox
        return inbox is not None and inbox.interjection_waiting()

    def _has_live_agent_tasks(self, root_turn_id: str) -> bool:
        def live(nodes: list[dict]) -> bool:
            for node in nodes:
                if node.get("status") in {"pending", "running"}:
                    return True
                children = node.get("children")
                if isinstance(children, list) and live(children):
                    return True
            return False

        return live(self.session_state.control_plane.tree(root_turn_id))

    def _terminate(
        self,
        status: str,
        *,
        reason: str,
        message: str,
        record_memory: bool,
        code: str = "",
        params: dict[str, str] | None = None,
    ) -> None:
        """Single exit path: mark, persist memory, checkpoint, emit.

        The Run says why it ended, and every interface shows that in its own
        language. The text already streamed stays what it is.
        """
        if status == "max_steps":
            self.session_state.mark_max_steps()
        else:
            self.session_state.mark_failed(error=message, code=code, params=params)
        active_run = self.session_state.active_run()
        if active_run is not None:
            self.runtime_resources.responses.finish_response(active_run.run_id)
        if record_memory:
            self._finalize_memory(
                None,
                extract_semantic=False,
                termination_reason=status,
            )
        self._checkpoint()
        self._run_events.agent_stop(status, reason=reason)

    def _model_label(self) -> str:
        # A subagent's session does not record its model; the client knows it.
        return self.session_state.model_name or str(getattr(self.llm, "model", "") or "")

    def _fail_run(self, exc: BaseException, *, record_memory: bool) -> None:
        detail = describe_model_error(exc)
        # The reason reaches every surface through the Run; the traceback is
        # for debugging only and must not be printed into a terminal UI.
        logger.warning("run failed: %s", detail)
        logger.debug("run failure traceback", exc_info=exc)
        self.last_error = detail
        if self.session_state.current_run_status() in {"completed", "failed", "cancelled", "interrupted"}:
            return
        code, params = model_error_display(exc, self._model_label())
        self.session_state.mark_failed(error=detail, code=code, params=params)
        active_run = self.session_state.active_run()
        if active_run is not None:
            self.runtime_resources.responses.finish_response(active_run.run_id)
        if record_memory:
            try:
                self._finalize_memory(None, extract_semantic=False, termination_reason="failed")
            except Exception:
                logger.warning("memory finalize after failure failed", exc_info=True)
        self._checkpoint()
        try:
            self._run_events.agent_stop("failed", reason=detail)
        except Exception:
            logger.warning("agent_stop hook failed", exc_info=True)

    def _turn_control(self, *, record_memory: bool) -> TurnControl:
        def finalize_memory(answer: str | None, *, extract_semantic: bool) -> None:
            if record_memory:
                self._finalize_memory(answer, extract_semantic=extract_semantic)

        def terminate(
            status: str, *, reason: str, message: str, code: str = "", params: dict[str, str] | None = None,
        ) -> None:
            self._terminate(
                status,
                reason=reason,
                message=message,
                record_memory=record_memory,
                code=code,
                params={"model": self._model_label(), **(params or {})},
            )

        return TurnControl(
            session=self.session_state,
            verifier=self.verifier,
            ui=self.ui,
            executor=self.executor,
            responses=self.runtime_resources.responses,
            max_verification_retries=self.max_verification_retries,
            max_consecutive_invalid=self.max_consecutive_invalid,
            record_run_event=self._run_events.record,
            record_usage=self._record_usage_for_turn,
            stop_if_cancelled=lambda: self._stop_if_cancelled(record_memory=record_memory),
            checkpoint=self._checkpoint,
            emit_agent_stop=self._run_events.agent_stop,
            finalize_memory=finalize_memory,
            terminate=terminate,
        )

    def _handle_final_turn(
        self,
        turn,
        content: str,
        usage_record: UsageRecord | None,
        counters: RetryCounters,
        *,
        record_memory: bool,
    ) -> tuple[str | None, str]:
        return handle_final_turn(
            self._turn_control(record_memory=record_memory),
            turn,
            content,
            usage_record,
            counters,
        )

    def _take_hook_feedback(self, *, record_memory: bool) -> bool:
        """Add what hooks said to the conversation. False when the turn is over, by a hook or by the person."""
        if self.lifecycle is None:
            return True
        feedback = self.lifecycle.take_feedback(self.session_state.agent_task_id, self._is_cancelled)
        if feedback.context:
            append_hook_context(self.session_state, feedback.context)
            self._checkpoint()
        if self._stop_if_cancelled(record_memory=record_memory):
            return False
        if feedback.stop is not None:
            self._terminate(
                "failed", reason="stopped by a hook", message=f"A lifecycle hook ended the turn: {feedback.stop}",
                record_memory=record_memory, code="error.hook_stopped", params={"reason": feedback.stop},
            )
            return False
        return True

    def _has_worked(self) -> bool:
        """Whether this run has called a tool."""
        run_id = self.session_state.active_run_id
        return any(turn.run_id == run_id and turn.tool_execution_ids for turn in self.session_state.turns)

    def _tell_what_ended(self) -> None:
        """Tell the model now, not after this turn, what ended in the background."""
        if self.ended_meanwhile is None or self.session_state.agent_task_id is not None:
            return
        try:
            notices = self.ended_meanwhile()
        except Exception:
            # They stay queued and are told after this turn.
            logger.warning("could not collect what ended in the background", exc_info=True)
            return
        for notice in notices:
            self._run_events.emit("runtime_event", notice)
            self.session_state.append_message(
                {"role": "user", "content": _event_message(notice)}, source=BACKGROUND_NOTICE_SOURCE,
            )
        if notices:
            self._checkpoint()

    def _deliver_interjections(self) -> None:
        # A cancelled turn leaves the messages queued for a turn of their own.
        if self._is_cancelled():
            return
        deliver_interjections(
            self.session_state, self.interjection_inbox, self._run_events, self._checkpoint,
        )

    def _handle_tool_calls_turn(
        self,
        turn,
        content: str,
        usage_record: UsageRecord | None,
        *,
        record_memory: bool,
    ) -> bool:
        return handle_tool_calls_turn(
            self._turn_control(record_memory=record_memory),
            turn,
            content,
            usage_record,
        )

    def _handle_invalid_turn(
        self,
        response: ContentDone,
        error: TurnAbort,
        usage_record: UsageRecord | None,
        counters: RetryCounters,
        *,
        record_memory: bool,
    ) -> str:
        return handle_invalid_turn(
            self._turn_control(record_memory=record_memory),
            response,
            error,
            usage_record,
            counters,
        )

    def _run_loop(
        self, max_steps: int, *, record_memory: bool = True,
        render_summary: bool = True,
    ) -> str | None:
        try:
            # Files that were edited since the last turn count from here on; within a turn the prompt stays as it is.
            if self._read_instructions is not None:
                self._project_instructions = self._read_instructions(self.session_state.workspace_dir)
            return self._run_loop_impl(max_steps, record_memory=record_memory)
        except Exception as exc:
            # A failed model request or tool round ends this Run, not the
            # session. The Run records why it failed so every surface (and a
            # later resume) sees a terminal state instead of "running".
            if self._is_cancelled():
                self._stop_if_cancelled(record_memory=record_memory)
                return None
            self._fail_run(exc, record_memory=record_memory)
            return None
        finally:
            if render_summary:
                self._render_usage_summary()
            self._checkpoint()

    def _run_loop_impl(
        self,
        max_steps: int,
        *,
        record_memory: bool = True,
    ) -> str | None:
        """运行当前 user turn 直到 final_answer 或耗尽步数。"""
        counters = RetryCounters()
        for step in range(max_steps):
            if self._stop_if_cancelled(record_memory=record_memory):
                return None
            if not self._take_hook_feedback(record_memory=record_memory):
                return None
            self._tell_what_ended()
            self.refresh_tools(new_turn=step == 0)
            reminders = self._ephemeral_reminders()
            try:
                response, usage_record = self._run_turn(reminders)
            except ContextBudgetExceeded as exc:
                self._terminate(
                    "failed",
                    reason="context budget exceeded",
                    message=f"The context could not be built inside the budget: {exc}",
                    record_memory=record_memory,
                    code="error.context_full",
                    params={"model": self._model_label(), "detail": str(exc)},
                )
                return None
            content = response.content
            if response.finish_reason == "cancelled":
                # Keep what was already shown, so history matches the screen.
                if content.strip():
                    self.session_state.record_assistant_turn(
                        assistant_raw=content,
                        parsed={
                            "content": content,
                            "reasoning": response.reasoning,
                            "reasoning_ms": response.reasoning_ms,
                            "request_id": response.request_id,
                            "tool_calls": [],
                            "final_answer": None,
                            "finish_reason": "cancelled",
                        },
                        assistant_message={"role": "assistant", "content": content},
                        route="final",
                    )
                self._stop_if_cancelled(record_memory=record_memory)
                return None
            try:
                turn = parse_turn(response, silence_ends=counters.invalid > 0 and self._has_worked())
                if any(
                    call.id in self.session_state.tool_executions
                    for call in turn.tool_calls
                ):
                    raise TurnAbort("Provider reused a tool call ID from an earlier turn")
                for call, recorded in zip(
                    turn.tool_calls, turn.parsed["tool_calls"], strict=True
                ):
                    # A name outside this request's schema fails only its own
                    # call; the dispatcher answers it without running anything.
                    call.name = self._tool_names.get(call.name, call.name)
                    recorded["name"] = call.name
                self.executor.model_callable_names = frozenset(self._tool_names.values())
                for call in turn.tool_calls:
                    meant = self.tool_dispatcher.intended_name(call)
                    if meant != call.name:
                        logger.info("a call of %s was meant for %s", call.name, meant)
                        wire = next((wire for wire, real in self._tool_names.items() if real == meant), meant)
                        rename_call(turn, call, meant, wire)
                counters.invalid = 0
                if turn.kind == "final":
                    answer, outcome = self._handle_final_turn(
                        turn, content, usage_record, counters,
                        record_memory=record_memory,
                    )
                    if outcome == "done":
                        return answer
                    if outcome != "retry":
                        return None
                    self._deliver_interjections()
                elif turn.kind == "tool_calls":
                    if not self._handle_tool_calls_turn(
                        turn, content, usage_record,
                        record_memory=record_memory,
                    ):
                        return None
                    counters.hook = 0
                    self._deliver_interjections()
            except TurnAbort as error:
                outcome = self._handle_invalid_turn(
                    response, error, usage_record, counters,
                    record_memory=record_memory,
                )
                if outcome != "retry":
                    return None
        self._terminate(
            "max_steps",
            reason="max steps reached",
            message=f"The step limit ({max_steps}) was reached before the task finished.",
            record_memory=record_memory,
        )
        return None
