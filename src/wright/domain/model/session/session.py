"""Session aggregate root for Wright agent executions."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from ....utils.token_counter import estimate_message_tokens
from ..agent.control import AgentControlPlane
from ..attachment import AttachmentRecord
from ..command.record import CommandRecord
from ..llm.usage import UsageRecord
from ..planning import PlanError, PlanManager
from ..tool import ArtifactRef, ToolCall, ToolResult
from ..workspace.project import ProjectContext
from .authorization import SessionAuthorization
from .block_marks import BLOCKS_KEY
from .conversation import (
    COMPACT_SUMMARY_SOURCE,
    USER_AUTHORED_SOURCES,
    USER_INPUT_SOURCE,
    ConversationMessage,
    ImagePart,
    MessageId,
    MessageRecord,
    TextPart,
    UserTurnInput,
)
from .environment import ExecutionEnvironment
from .goal import Goal
from .imported import SESSION_IMPORTED_SOURCE
from .moved import SESSION_MOVED_SOURCE
from .quotes import clean_quotes, for_model, said_on_pages
from .records import (
    CallId,
    SessionLifecycle,
    ToolExecutionRecord,
    ToolExecutionTerminal,
    TurnRecord,
    VerificationRecord,
)
from .request_places import ConversationTools, PlacedReminder
from .run import TERMINAL_RUN_STATUSES, RunRecord, RunStatus, new_run_id
from .side import MAIN_CONVERSATION_SOURCE
from .transcript import DelegatedTranscript
from .user_text import request_title, user_words

# Label every interactive session starts with until the user names it.
INTERACTIVE_SESSION_LABEL = "(interactive session)"
# Model calls one user turn may take. A fuse against runaway loops, not a cap on the work.
DEFAULT_MAX_STEPS = 500
# ``parsed["finish_reason"]`` of a reply whose process stopped while it was arriving.
CUT_OFF_REPLY = "interrupted"


class HistoryRewriteError(ValueError):
    """The history cannot be cut at the requested message."""


# Messages Wright writes about the session itself.
_NOT_TALK = frozenset({
    "system_instruction", COMPACT_SUMMARY_SOURCE, MAIN_CONVERSATION_SOURCE, SESSION_IMPORTED_SOURCE, SESSION_MOVED_SOURCE,
})


@dataclass
class Session:
    session_id: str
    workspace_dir: Path
    cwd: Path

    turns: list[TurnRecord]
    # wire 内容唯一存放在 MessageRecord.message;turns 只用稳定 id 贴注解,
    # 不依赖 message_records 的当前位置。
    message_records: list[MessageRecord]

    tool_executions: dict[CallId, ToolExecutionRecord]
    commands: dict[str, CommandRecord]
    plan_manager: PlanManager
    authorization: SessionAuthorization = field(repr=False)
    # A stable label for the long-lived conversation, not the current task.
    # Every executable goal belongs to its RunRecord.
    session_label: str = ""
    lifecycle: SessionLifecycle = "open"
    # Durable state is grouped by project_root. workspace_dir remains the
    # actual execution directory for compatibility with existing tools.
    project_root: Path | None = None
    environment: ExecutionEnvironment = "local"
    execution_mode: str = "sandbox"
    base_commit: str | None = None
    base_branch: str | None = None
    branch_name: str | None = None
    # When something was last said or done here. Opening, closing, renaming or moving it is not that.
    talked_at: float | None = None
    # Authoritative per-execution state.  Legacy fields below are projections
    # retained while Agent/Tool APIs are migrated.
    runs: dict[str, RunRecord] = field(default_factory=dict)
    active_run_id: str | None = None
    # What it keeps working toward over several turns, if the user set one.
    goal: Goal | None = None
    # MCP servers this conversation has turned off: their tools are neither
    # shown to the model nor callable until turned back on.
    disabled_mcp_servers: list[str] = field(default_factory=list)
    # The blocks this conversation is put together from; None follows the settings it is opened with.
    blocks: list[str] | None = None
    # The presets it can call on, by id; None for those fitted into its own one.
    works: list[str] | None = None
    # Others that the person named with "@". Nothing is handed to them unasked.
    called_works: list[str] = field(default_factory=list)
    # Whether the project's instructions are in its prompt, and in those of its subagents. Follows the blocks.
    project_instructions: bool = True
    # The work it runs as, as it was last seen; see ``domain.model.work``. None is Wright as the settings make it.
    work: dict[str, Any] | None = None
    # Root 与所有子 Agent 共享同一个控制面；子 session 用 agent_task_id
    # 标记自己在任务树中的位置，root 则为 None。
    control_plane: AgentControlPlane = field(default_factory=AgentControlPlane)
    agent_task_id: str | None = None
    agent_root_turn_id: str = ""
    # Whose record of file changes a subagent writes to: the root session, and
    # the call there that started this branch of subagents. None for a root.
    changes_owner: tuple[str, str] | None = None
    # False for a subagent in a directory of its own: its changes are recorded when they are merged.
    records_changes: bool = True
    # Durable commit markers make a completed user turn idempotent across
    # crashes.  Status is presentation state; this ledger is the replay guard.
    committed_turn_ids: list[str] = field(default_factory=list)
    # Episode snapshots waiting for background agents. Missing on old checkpoints.
    pending_episode_finalizes: list[dict[str, Any]] = field(default_factory=list)
    # Extraction decisions keyed by root_run_id. A stored decision is not retried.
    # A crash before this field is checkpointed can call the model again.
    semantic_extract_receipts: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 当前 user turn 从哪个全局 step 之后开始。Verifier 用它隔离多轮 REPL 中
    # 旧任务的工具证据；checkpoint/resume 也靠它恢复本轮边界。
    active_turn_start_step: int = 0
    active_turn_start_message_index: int = 0
    last_usage: UsageRecord | None = None
    total_usage: UsageRecord = field(default_factory=lambda: UsageRecord())

    task_usage_start: UsageRecord = field(default_factory=lambda: UsageRecord())

    # The active main-model choice is session state so /model survives resume.
    model_name: str | None = None
    # Chosen for this conversation; None follows the llm.reasoning_effort setting.
    reasoning_effort: str | None = None
    # Tokenizer estimate of the last assembled model request. Not billing usage.
    request_context_breakdown: dict[str, Any] = field(default_factory=dict)
    # Per request, oldest first: the tokenizer estimate and, once the request
    # returned, the provider's prompt token count. Feeds the Context tab.
    context_history: list[dict[str, int]] = field(default_factory=list)
    # Tool results no longer sent to the model since a long pause, by message id. The records keep them.
    left_out_results: list[str] = field(default_factory=list)
    # Tool results left out of a request before the model saw them, by message id, as they were too large together.
    unseen_results: list[str] = field(default_factory=list)
    # The tools and instructions its requests began with and what changed since, by how the provider loads found tools.
    request_tools: dict[str, ConversationTools] = field(default_factory=dict)
    # Where the last request had its reminders; the next one keeps them there.
    placed_reminders: tuple[PlacedReminder, ...] = ()
    # Non-image uploads. Bytes stay outside the edited workspace.
    documents: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Resolved once for a session.  A transcript with Responses reasoning items
    # cannot safely change wire protocols midway through a resumed task.
    llm_transport: str | None = None
    # Binary bytes belong to AttachmentStore; checkpoints keep this compact
    # registry and user messages refer to attachment ids through ``parts``.
    attachments: dict[str, AttachmentRecord] = field(default_factory=dict)

    # Durable-history estimate, updated as records are appended. It is never
    # presented as provider usage.
    context_tokens: int = 0
    # Last complete request estimate: history + transient instructions + tool
    # schemas + output reserve. Unlike ``last_usage``, this is local only.
    request_context_tokens: int = 0

    step_count: int = 0
    max_steps: int = 25
    message_id_counter: int = 0
    _cwd_lock: threading.RLock = field(
        default_factory=threading.RLock, repr=False
    )
    _commands_lock: threading.RLock = field(
        default_factory=threading.RLock, repr=False
    )

    def __post_init__(self) -> None:
        if self.execution_mode not in {"sandbox", "host"}:
            raise ValueError("execution_mode must be sandbox or host")
        if self.authorization.session_id != self.session_id:
            raise ValueError("Session authorization identity must match its owner")
        self.authorization.read_user_texts_from(self._user_texts)

    def _user_texts(self) -> list[str]:
        """What the user typed, without the files attached to it."""
        texts: list[str] = []
        for record in list(self.message_records):
            if record.source in USER_AUTHORED_SOURCES and record.message.get("role") == "user":
                texts.append(user_words(str(record.message.get("content") or ""))[0])
                if said := said_on_pages(record.message.get("quotes") or ()):
                    texts.append(said)
        return texts

    @classmethod
    def create(
        cls,
        initial_goal: str,
        workspace_dir: Path,
        max_steps: int = DEFAULT_MAX_STEPS,
        *,
        session_id: str | None = None,
        project_root: Path | None = None,
        environment: ExecutionEnvironment = "local",
        execution_mode: str = "sandbox",
        base_commit: str | None = None,
        branch_name: str | None = None,
        base_branch: str | None = None,
    ) -> Session:
        execution_root = workspace_dir.resolve()
        identity = session_id or uuid4().hex[:6]
        return cls(
            session_id=identity,
            authorization=SessionAuthorization(identity),
            session_label=initial_goal,
            workspace_dir=execution_root,
            cwd=execution_root,
            project_root=(project_root or execution_root).resolve(),
            environment=environment,
            execution_mode=execution_mode,
            base_commit=base_commit,
            branch_name=branch_name,
            base_branch=base_branch,
            turns=[],
            message_records=[],
            tool_executions={},
            commands={},
            plan_manager=PlanManager(),
            max_steps=max_steps,
        )

    def get_cwd(self) -> Path:
        with self._cwd_lock:
            return self.cwd

    def set_cwd(self, cwd: Path) -> None:
        if not isinstance(cwd, Path):
            raise TypeError("Session.set_cwd requires pathlib.Path")
        with self._cwd_lock:
            self.cwd = cwd.resolve()

    def relocate(self, context: ProjectContext) -> None:
        """Go on in another directory, in the same folder of it if that exists there."""
        old, new = self.workspace_dir.resolve(), context.execution_root.resolve()
        cwd = self.get_cwd()
        inside = new / cwd.relative_to(old) if cwd.is_relative_to(old) else new
        self.workspace_dir = new
        self.set_cwd(inside if inside.is_dir() else new)
        self.environment = context.environment
        self.base_commit = context.base_commit
        self.base_branch = context.base_branch
        self.branch_name = context.branch_name

    def take_up(self, transcript: DelegatedTranscript) -> None:
        """Go on from what an earlier session of the same work holds. Only for one that is still empty."""
        if self.message_records:
            raise ValueError("a session with messages cannot take up another")
        self.message_records = deepcopy(transcript.message_records)
        self.tool_executions = dict(transcript.tool_executions)
        self.turns = list(transcript.turns)
        self.step_count = max((turn.step for turn in self.turns), default=0)
        self.message_id_counter = max((int(record.id.rpartition("_")[2]) for record in self.message_records), default=0)
        self.context_tokens = sum(estimate_message_tokens(for_model(record.message)) for record in self.message_records)
        cwd = Path(transcript.cwd) if transcript.cwd else self.workspace_dir
        self.set_cwd(cwd if cwd.is_dir() else self.workspace_dir)

    def register_command(self, record: CommandRecord) -> None:
        """Store command metadata. The command runtime owns process handles."""
        with self._commands_lock:
            self.commands[record.command_id] = record

    def get_command(self, command_id: str) -> CommandRecord | None:
        with self._commands_lock:
            return self.commands.get(command_id)

    def list_commands(self) -> list[CommandRecord]:
        """Return command metadata without output logs or process handles."""
        with self._commands_lock:
            return list(self.commands.values())

    def mark_commands_cancel_requested(
        self, command_ids: tuple[str, ...], reason: str
    ) -> None:
        """Reflect a runtime shutdown in command metadata."""
        with self._commands_lock:
            for command_id in command_ids:
                record = self.commands.get(command_id)
                if record is not None and record.disposition == "running":
                    record.cancel_requested = True
                    record.cancel_reason = reason[:1_000]

    def _next_step(self) -> int:
        self.step_count += 1
        return self.step_count

    def begin_user_turn(self, prompt: str) -> None:
        """记录当前任务目标及其证据边界。"""
        self.task_usage_start = UsageRecord(**vars(self.total_usage))
        self.active_turn_start_step = self.step_count
        self.active_turn_start_message_index = len(self.message_records)
        self.begin_run(
            prompt,
            source="subagent" if self.agent_task_id is not None else "user_input",
        )
        if self.agent_task_id is None:
            # Legacy task-control IDs remain stable for existing subagent
            # checkpoints; RunRecord owns the new independent execution id.
            self.agent_root_turn_id = f"{self.session_id}:{self.active_turn_start_message_index}"

    def begin_run(self, goal: str, *, source: str, parent_run_id: str | None = None) -> RunRecord:
        """Create the sole writable record for one root execution."""
        run = RunRecord(new_run_id(), self.session_id, source, goal, parent_run_id=parent_run_id)
        run.root_run_id = parent_run_id or run.run_id
        run.start()
        self.runs[run.run_id] = run
        self.active_run_id = run.run_id
        return run

    def begin_continuation_run(self, goal: str, *, source: str) -> RunRecord:
        """Continue a completed Run without reopening its terminal record."""
        parent = self.active_run()
        if parent is None:
            raise ValueError("runtime continuation requires an existing Run")
        if parent.status not in TERMINAL_RUN_STATUSES:
            raise ValueError("runtime continuation requires a terminal parent Run")
        run = self.begin_run(goal, source=source, parent_run_id=parent.run_id)
        run.root_run_id = parent.root_run_id or parent.run_id
        run.model_config = dict(parent.model_config)
        run.plan = self.plan_manager.snapshot()
        return run

    def active_run(self) -> RunRecord | None:
        return self.runs.get(self.active_run_id or "")

    def current_run(self) -> RunRecord | None:
        """Return the active run, or the most recently created run for history views."""
        return self.active_run() or next(reversed(self.runs.values()), None)

    def current_run_status(self) -> RunStatus | Literal["idle"]:
        run = self.current_run()
        return run.status if run is not None else "idle"

    def run_failure(self) -> tuple[str, dict[str, str]]:
        """The code and parameters of the common failure that ended the current run, if one did."""
        run = self.current_run()
        return (run.error_code, dict(run.error_params)) if run is not None and run.status == "failed" else ("", {})

    def current_goal(self) -> str:
        """Project the current/most-recent Run goal without duplicating it."""
        run = self.current_run()
        if run is not None and run.source == "runtime_event":
            root = self.runs.get(run.root_run_id)
            if root is not None:
                return root.goal
        return run.goal if run is not None else self.session_label

    def display_title(self) -> str:
        """The name a person recognizes: their label, else the first request.

        Unlike :meth:`current_goal`, follow-up turns ("ok", "?") never rename
        the task.
        """
        label = self.session_label.strip()
        if label and label != INTERACTIVE_SESSION_LABEL:
            return label
        for run in self.runs.values():
            if run.source == "user_input" and run.goal:
                return request_title(run.goal)
        # A goal whose first turn was stopped before it began has only turns of its own.
        return request_title(self.goal.objective) if self.goal is not None else self.current_goal()

    def _next_message_id(self) -> MessageId:
        self.message_id_counter += 1
        return f"msg_{self.message_id_counter}"

    @property
    def messages(self) -> tuple[dict[str, Any], ...]:
        """只读兼容视图:外部不能靠 append 绕过 Session.append_message。"""
        return tuple(self.wire_messages())

    def wire_messages(self) -> list[dict[str, Any]]:
        """Compatibility projection for text-only Chat Completions callers.

        Provider adapters consume :meth:`conversation_messages` so internal
        attachment references and Responses state never leak to a wire request.
        """
        return [
            deepcopy({
                key: value
                for key, value in for_model(record.message).items()
                if key not in {"parts", "attachments", "provider_state"}
            })
            for record in self.message_records
        ]

    def conversation_messages(self) -> list[dict[str, Any]]:
        """Return provider-neutral message records without mutable internals."""
        return [deepcopy(for_model(record.message)) for record in self.message_records]

    def append_message(
        self, message: dict[str, Any], *, source: str | None = None,
    ) -> MessageId:
        """把一条消息落进 wire 记录,同步累加 running total,返回稳定 id。

        这是 wire 的【唯一追加入口】:context_tokens 要准,就不能让任何人绕过它
        直接改 message_records。追加时用估算累加;assistant 那条的估算会在
        record_usage_for_turn 里被 prompt+completion 的估算锚点覆盖掉。
        """
        message_id = self._next_message_id()
        durable_message = deepcopy(message)
        message_source = source or {
            "user": "user_input",
            "assistant": "model_output",
            "tool": "tool_result",
            "system": "system_instruction",
        }.get(str(durable_message.get("role", "")), "system_feedback")
        self.message_records.append(MessageRecord(
            id=message_id, message=durable_message, source=message_source,
        ))
        self.context_tokens += estimate_message_tokens(for_model(durable_message))
        if message_source not in _NOT_TALK:
            self.talked_at = time.time()
        return message_id

    def append_user_message(
        self, prompt: str, attachment_ids: list[str] | tuple[str, ...] = (),
        *, quotes: Iterable[dict[str, Any]] = (), source: str | None = None, blocks: dict[str, Any] | None = None,
    ) -> MessageId:
        """Append a normalized user message with optional durable image parts and quotes, and a ``block_mark``."""
        turn = UserTurnInput(prompt=prompt, attachment_ids=tuple(attachment_ids))
        quoted = clean_quotes(list(quotes))
        if not turn.prompt.strip() and not turn.attachment_ids and not quoted:
            raise ValueError("a user message needs text or an attachment")
        unknown = [item for item in turn.attachment_ids if item not in self.attachments]
        if unknown:
            raise ValueError("unknown attachment id")
        parts = ([TextPart(turn.prompt)] if turn.prompt else []) + [
            ImagePart(attachment_id) for attachment_id in turn.attachment_ids
        ]
        message = ConversationMessage("user", parts).to_dict()  # type: ignore[arg-type]
        kept = {"quotes": quoted, BLOCKS_KEY: blocks}
        return self.append_message({**message, **{key: value for key, value in kept.items() if value}}, source=source)

    def note_blocks(self, on: Iterable[str]) -> None:
        """Blocks came in during the turn: keep on its message what the next one is compared with."""
        for record in reversed(self.message_records):
            if record.message.get("role") == "user":
                # A new dict, since a saved one is not encoded again.
                mark = record.message.get(BLOCKS_KEY) or {"work": str((self.work or {}).get("id") or "")}
                record.message = {**record.message, BLOCKS_KEY: {**mark, "on": list(on)}}
                return

    def attachment_records(
        self, attachment_ids: list[str] | tuple[str, ...],
    ) -> list[AttachmentRecord]:
        records = [self.attachments.get(item) for item in attachment_ids]
        if any(item is None for item in records):
            raise ValueError("unknown attachment id")
        return [item for item in records if item is not None]

    def artifact(self, artifact_id: str) -> ArtifactRef | None:
        """A file one of this session's tools delivered; other sessions' files are not found."""
        results = (execution.result for execution in self.tool_executions.values())
        return next((ref for result in results if result is not None for ref in result.artifacts if ref.id == artifact_id), None)

    def _append_assistant_message(self, content: str) -> MessageId:
        """把这轮 assistant 原文落进 wire 记录,返回它的稳定 id。

        turns 只存 message_id 来【引用】原文,不再复制一份字符串:
        wire 内容唯一存放在 MessageRecord.message,turns 是按 id 贴在上面的注解层。
        compaction 可以改写/删除/合并非 assistant 记录,但被 turn 引用的
        assistant 记录必须保留,除非未来把 assistant 原文归档到 TurnRecord。
        """
        return self.append_message({"role": "assistant", "content": content})

    def assistant_raw(self, turn: TurnRecord) -> str:
        """按 turn 记的 message_id 取回这轮 assistant 原文。"""
        for record in self.message_records:
            if record.id == turn.message_id:
                content = record.message.get("content")
                return content if isinstance(content, str) else ""
        raise KeyError(f"Assistant message not found: {turn.message_id}")

    def record_assistant_turn(
        self,
        assistant_raw: str,
        parsed: dict,
        route: Literal["tool_calls", "final"],
        tool_calls: list[ToolCall] | None = None,
        *,
        assistant_message: dict | None = None,
    ) -> TurnRecord:
        """记录一轮合法 assistant 输出。

        session 只记录已经解析好的事件,不负责解析 JSON。这样协议解析可以留在
        util/protocol 层,以后换输出协议时不会污染状态层。
        """
        tool_calls = tool_calls or []

        if route == "tool_calls" and not tool_calls:
            raise ValueError("route='tool_calls' requires tool_calls")
        if route == "final" and tool_calls:
            raise ValueError("route='final' must not include tool_calls")

        tool_execution_ids: list[CallId] = []
        for tool_call in tool_calls:
            if not tool_call.id:
                raise ValueError("ToolCall has no id; cannot create a tool execution record")
            if tool_call.id in self.tool_executions or tool_call.id in tool_execution_ids:
                raise ValueError(f"duplicate tool_call id: {tool_call.id}")

            tool_execution_ids.append(tool_call.id)

        # 校验全部通过后才落 wire / 改状态:
        # 上面任一 raise 都不能留下半截 message 或 tool_execution。
        step = self._next_step()
        if assistant_message is None:
            assistant_message = {"role": "assistant", "content": assistant_raw or None}
            if tool_calls:
                assistant_message["tool_calls"] = [
                    {"id": call.id, "type": "function", "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    }} for call in tool_calls
                ]
        message_id = self.append_message(assistant_message)

        for tool_call in tool_calls:
            self.tool_executions[tool_call.id] = ToolExecutionRecord(
                call=tool_call,
                result=None,
                step=step,
                status="pending",
            )

        turn = TurnRecord(
            step=step,
            message_id=message_id,
            parsed=parsed,
            route=route,
            tool_execution_ids=tool_execution_ids,
            error=None,
        )
        self.turns.append(turn)
        run = self.active_run()
        if run is not None:
            turn.run_id = run.run_id
            turn.step_id = f"step_{uuid4().hex}"
            run.step_ids.append(turn.step_id)
            run.tool_execution_ids.extend(tool_execution_ids)
            for call_id in tool_execution_ids:
                self.tool_executions[call_id].run_id = run.run_id
                self.tool_executions[call_id].step_id = turn.step_id
        return turn

    def record_cut_off_reply(self, text: str) -> None:
        """Keep the visible part of a reply whose process stopped while it was arriving.

        The model is told that it is not a finished answer. Two sources may know
        the same reply up to different points; the longer one stays.
        """
        if not text.strip():
            return
        last = self.turns[-1] if self.turns else None
        if last is not None and last.run_id == (self.active_run_id or ""):
            record = next((item for item in reversed(self.message_records) if item.id == last.message_id), None)
            kept = str(record.message.get("content") or "") if record is not None else ""
            if kept.strip() == text.strip():
                return
            if record is not None and last.parsed.get("finish_reason") == CUT_OFF_REPLY:
                if text.startswith(kept):
                    self.context_tokens -= estimate_message_tokens(record.message)
                    record.message = {**record.message, "content": text}
                    last.parsed = {**last.parsed, "content": text}
                    self.context_tokens += estimate_message_tokens(record.message)
                    return
                if kept.startswith(text):
                    return
        self.record_assistant_turn(
            assistant_raw=text,
            parsed={
                "content": text, "reasoning": "", "tool_calls": [], "final_answer": None,
                "finish_reason": CUT_OFF_REPLY,
            },
            route="final",
        )
        self.append_message({"role": "user", "content": json.dumps({
            "error": "Wright stopped while you were writing the reply above. It is unfinished: only this text "
                     "was kept, and no tool call in it ran.",
        })}, source="system_feedback")

    def record_invalid_turn(
        self,
        assistant_raw: str,
        error: str,
        parsed: dict | None = None,
    ) -> TurnRecord:
        """记录一轮无效 assistant 输出,比如 JSON 解析失败或 route 失败。"""
        step = self._next_step()
        message_id = self._append_assistant_message(assistant_raw)
        turn = TurnRecord(
            step=step,
            message_id=message_id,
            parsed=parsed or {},
            route="invalid",
            tool_execution_ids=[],
            error=error,
        )
        self.turns.append(turn)
        run = self.active_run()
        if run is not None:
            turn.run_id, turn.step_id = run.run_id, f"step_{uuid4().hex}"
            run.step_ids.append(turn.step_id)
        return turn

    def record_tool_execution(
        self,
        call_id: CallId,
        result: ToolResult,
        status: ToolExecutionTerminal | None = None,
        started_at: float | None = None,
        ended_at: float | None = None,
    ) -> ToolExecutionRecord:
        """把某个 tool_call 的执行结果写回全局索引。"""
        execution = self.tool_executions.get(call_id)
        if execution is None:
            raise KeyError(f"Unknown tool_call id: {call_id}")

        execution.result = result
        execution.status = status or ("succeeded" if result.ok else "failed")
        if started_at is not None:
            execution.started_at = started_at
        if ended_at is not None:
            execution.ended_at = ended_at

        return execution

    def record_usage_for_turn(self, turn: TurnRecord, usage: UsageRecord) -> None:
        turn.usage = usage
        self.last_usage = usage
        # Provider usage is accounting only.  Keep the durable-history estimate
        # separate: it cannot be inferred from a provider's current request.
        self.context_tokens = sum(
            estimate_message_tokens(for_model(record.message))
            for record in self.message_records
        )
        self.add_usage(usage)
        run = self.active_run()
        if run is not None:
            for name, value in vars(usage).items():
                run.usage[name] = run.usage.get(name, 0) + value

    def add_usage(self, usage: UsageRecord) -> None:
        """累计消费；辅助请求不改变主对话的上下文估算。"""
        self.total_usage.add(usage)

    def task_usage(self) -> UsageRecord:
        usage = UsageRecord(**{
            name: max(0, value - getattr(self.task_usage_start, name))
            for name, value in vars(self.total_usage).items()
        })
        return self._with_subagents(usage, self.agent_root_turn_id)

    def session_usage(self) -> UsageRecord:
        """What the whole conversation took so far, its subagents included."""
        return self._with_subagents(UsageRecord(**vars(self.total_usage)))

    def fresh_tokens(self) -> int:
        """Tokens of the whole conversation that cost full price: what the provider had cached is left out."""
        usage = self.session_usage()
        return max(0, usage.prompt_tokens - usage.cache_read_tokens) + usage.completion_tokens

    def _with_subagents(self, usage: UsageRecord, root_turn_id: str | None = None) -> UsageRecord:
        if self.agent_task_id is None:
            for task in self.control_plane.snapshot()["tasks"]:
                if root_turn_id is None or task["root_turn_id"] == root_turn_id:
                    for name, value in task["usage"].items():
                        setattr(usage, name, getattr(usage, name) + value)
        return usage

    def record_verification(
        self,
        turn: TurnRecord,
        approved: bool,
        issues: list[dict[str, str]],
    ) -> VerificationRecord:
        if turn not in self.turns or turn.route != "final":
            raise ValueError("verification can only attach to a recorded final turn")
        record = VerificationRecord(approved=approved, issues=issues)
        turn.verification = record
        return record

    def mark_completed(self) -> None:
        turn_id = self.agent_root_turn_id
        if turn_id and turn_id not in self.committed_turn_ids:
            self.committed_turn_ids.append(turn_id)
            self.committed_turn_ids = self.committed_turn_ids[-1_000:]
        run = self.active_run()
        if run is not None:
            run.plan = self.plan_manager.snapshot()
            run.finish("completed")

    def is_turn_committed(self, turn_id: str | None = None) -> bool:
        candidate = self.agent_root_turn_id if turn_id is None else turn_id
        return bool(candidate and candidate in self.committed_turn_ids)

    def revoke_turn_commit(self, turn_id: str | None = None) -> None:
        candidate = self.agent_root_turn_id if turn_id is None else turn_id
        if candidate:
            self.committed_turn_ids = [
                item for item in self.committed_turn_ids if item != candidate
            ]

    def user_message_index(self, message_id: MessageId) -> int:
        """Position of a message the user typed as a new turn (not an interjection)."""
        for index, record in enumerate(self.message_records):
            if record.id == message_id:
                if record.source != USER_INPUT_SOURCE or record.message.get("role") != "user":
                    raise HistoryRewriteError("only a message that started a turn can be rewound to")
                return index
        raise HistoryRewriteError("message not found in this session")

    def calls_split_at(self, end: int) -> tuple[set[str], set[str]]:
        """Ids of the tool calls before message ``end``, and from it on."""
        return _message_calls(self.message_records[:end]), _message_calls(self.message_records[end:])

    def turn_end_index(self, message_id: MessageId) -> int:
        """Index just past the turn that contains ``message_id``."""
        position = next(
            (index for index, record in enumerate(self.message_records) if record.id == message_id),
            None,
        )
        if position is None:
            raise HistoryRewriteError("message not found in this session")
        for index in range(position + 1, len(self.message_records)):
            if self.message_records[index].source == USER_INPUT_SOURCE:
                return index
        return len(self.message_records)

    def recorded_result(self, message_id: str) -> dict[str, Any] | None:
        """The message with which the model was given the result of a tool, or None when that message is none."""
        message = next((item.message for item in self.message_records if item.id == message_id), {})
        return message if message.get("role") == "tool" and isinstance(message.get("content"), str) else None

    def recorded_call(self, call_id: str) -> dict[str, Any] | None:
        """The name and arguments the model called a tool with."""
        return next((
            call.get("function") for item in reversed(self.message_records)
            for call in item.message.get("tool_calls") or () if call.get("id") == call_id
        ), None)

    def truncate_history(self, end: int) -> None:
        """Forget every turn that starts at or after message ``end``.

        Only conversation records are cut. Files the dropped turns changed,
        usage already billed, and memory already written stay as they are.
        Ids keep counting up, so a dropped id is never handed out again.
        """
        if not 0 <= end <= len(self.message_records):
            raise HistoryRewriteError("cut point is outside the history")
        if end < len(self.message_records) and self.message_records[end].source != USER_INPUT_SOURCE:
            raise HistoryRewriteError("history can only be cut where a turn starts")
        dropped = self.message_records[end:]
        if not dropped:
            return
        active = self.active_run()
        if active is not None and active.status not in TERMINAL_RUN_STATUSES:
            raise HistoryRewriteError("a turn is still running")
        dropped_ids = {record.id for record in dropped}
        dropped_calls = _message_calls(dropped)
        kept_turns: list[TurnRecord] = []
        for turn in self.turns:
            if turn.message_id in dropped_ids:
                dropped_calls.update(turn.tool_execution_ids)
            else:
                kept_turns.append(turn)
        # The n-th user Run belongs to the n-th user message; align from the
        # newest, as the timeline does. Everything a dropped Run started after
        # it (runtime-event continuations) goes with it.
        dropped_user_turns = sum(1 for record in dropped if record.source == USER_INPUT_SOURCE)
        user_runs = [run for run in self.runs.values() if run.source == "user_input"]
        first_dropped = user_runs[-dropped_user_turns] if 0 < dropped_user_turns <= len(user_runs) else (
            user_runs[0] if user_runs else None
        )
        if first_dropped is not None:
            run_ids = list(self.runs)
            for run_id in run_ids[run_ids.index(first_dropped.run_id):]:
                del self.runs[run_id]
                if self.semantic_extract_receipts.get(run_id, {}).get("status") == "queued":
                    del self.semantic_extract_receipts[run_id]
        if self.active_run_id not in self.runs:
            self.active_run_id = None

        del self.message_records[end:]
        self.left_out_results = [item for item in self.left_out_results if item not in dropped_ids]
        self.unseen_results = [item for item in self.unseen_results if item not in dropped_ids]
        self.turns = kept_turns
        for call_id in dropped_calls:
            self.tool_executions.pop(call_id, None)
        prefix = f"{self.session_id}:"
        self.committed_turn_ids = [
            item for item in self.committed_turn_ids
            if not (item.startswith(prefix) and _turn_index(item, prefix) >= end)
        ]
        if self.agent_root_turn_id.startswith(prefix) and _turn_index(self.agent_root_turn_id, prefix) >= end:
            self.agent_root_turn_id = ""
        self.active_turn_start_message_index = min(self.active_turn_start_message_index, end)
        self.context_tokens = sum(estimate_message_tokens(for_model(record.message)) for record in self.message_records)
        self.request_context_tokens = 0
        self.request_context_breakdown = {}
        self.context_history = []
        self._restore_plan()

    def _restore_plan(self) -> None:
        """Bring back the plan as the newest kept Run left it."""
        latest = next(reversed(self.runs.values()), None)
        snapshot = latest.plan if latest is not None else {}
        revision = self.plan_manager.revision
        try:
            if not snapshot:
                raise PlanError("no plan to restore", code="plan.snapshot")
            self.plan_manager.restore(deepcopy(snapshot))
        except PlanError:
            self.plan_manager.reset()
        # Revisions only move forward; viewers use them to notice a change.
        self.plan_manager.revision = max(self.plan_manager.revision, revision + 1)

    def detach_as_fork(self, session_id: str, *, end: int) -> Session:
        """Turn this copy into a new session holding history up to ``end``.

        Call it on a private copy (for example one just loaded from the
        checkpoint): its record containers move to the new session. The fork
        keeps the modes but none of the per-session grants, and none of the
        source's live commands, child agents, or pending memory work.
        """
        if not session_id or session_id == self.session_id:
            raise HistoryRewriteError("a fork needs a new session id")
        self.truncate_history(end)
        old_prefix, new_prefix = f"{self.session_id}:", f"{session_id}:"
        authorization = SessionAuthorization(
            session_id,
            permission_mode=self.authorization.permission_mode,
            interaction_mode=self.authorization.interaction_mode,
        )
        for run in self.runs.values():
            run.session_id = session_id
        title = self.display_title()
        return replace(
            self,
            session_id=session_id,
            authorization=authorization,
            session_label=f"{title} (fork)",
            control_plane=AgentControlPlane(),
            agent_task_id=None,
            commands={},
            pending_episode_finalizes=[],
            semantic_extract_receipts={},
            active_run_id=None,
            committed_turn_ids=[
                new_prefix + item.removeprefix(old_prefix) if item.startswith(old_prefix) else item
                for item in self.committed_turn_ids
            ],
            agent_root_turn_id=(
                new_prefix + self.agent_root_turn_id.removeprefix(old_prefix)
                if self.agent_root_turn_id.startswith(old_prefix) else self.agent_root_turn_id
            ),
            talked_at=time.time(),
            _cwd_lock=threading.RLock(),
            _commands_lock=threading.RLock(),
        )

    def as_conversation(self, label: str) -> Session:
        """A finished delegated session as one a person can open and continue.

        It keeps its id, so the file changes recorded under it stay with it,
        and none of the grants of the session that started it.
        """
        control = self.control_plane.below(self.agent_task_id) if self.agent_task_id else self.control_plane
        return replace(
            self,
            session_label=label,
            authorization=SessionAuthorization(
                self.session_id,
                permission_mode=self.authorization.permission_mode,
                interaction_mode=self.authorization.interaction_mode,
            ),
            control_plane=control,
            agent_task_id=None,
            runs={
                run_id: replace(run, source="user_input") if run.source == "subagent" else run
                for run_id, run in self.runs.items()
            },
            commands={},
            # It goes on as a main agent, whose instructions are others.
            request_tools={},
            placed_reminders=(),
            max_steps=DEFAULT_MAX_STEPS,
            _cwd_lock=threading.RLock(),
            _commands_lock=threading.RLock(),
        )

    def mark_max_steps(self) -> None:
        if self.active_run() is not None:
            run = self.active_run()
            if run.status not in TERMINAL_RUN_STATUSES:
                run.finish("failed", error="max steps reached")
                run.error_code, run.error_params = "error.step_limit", {"max_steps": str(self.max_steps)}

    def mark_failed(self, error: str = "", code: str = "", params: dict[str, str] | None = None) -> None:
        run = self.active_run()
        if run is not None and run.status not in TERMINAL_RUN_STATUSES:
            run.finish("failed", error=error)
            run.error_code, run.error_params = code, dict(params or {})

    def mark_interrupted(self, error: str = "") -> None:
        """A run whose process stopped before it reached a terminal state."""
        if self.active_run() is not None:
            self.active_run().finish("interrupted", error=error)

    def mark_cancelled(self) -> None:
        if self.active_run() is not None:
            self.active_run().finish("cancelled", error="cancellation requested")


def _message_calls(records: Iterable[MessageRecord]) -> set[str]:
    return {
        str(call.get("id") or "")
        for record in records
        for call in record.message.get("tool_calls") or []
        if isinstance(call, dict)
    }


def _turn_index(turn_id: str, prefix: str) -> int:
    """Message index encoded in a root turn id; unknown shapes count as kept."""
    try:
        return int(turn_id.removeprefix(prefix))
    except ValueError:
        return -1
