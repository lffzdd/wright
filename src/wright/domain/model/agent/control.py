"""Thread-safe control plane for the local Agent task tree.

The control plane owns orchestration state, not execution. ``subagent.py`` runs
child Agents; this module gives every child a stable identity, lifecycle,
shared budgets, cancellation propagation, checkpointable state, and a compact
tree view. Child transcripts remain isolated inside their own Session.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from ....core.logger import get_logger

logger = get_logger(__name__)


AgentTaskStatus = Literal[
    "pending", "running", "completed", "failed", "cancelled", "timed_out"
]
TERMINAL_AGENT_TASK_STATUSES = frozenset({
    "completed", "failed", "cancelled", "timed_out"
})


# Delegations whose transcript is kept for display; older ones keep their record only.
TRANSCRIPTS_KEPT = 32
# Longest short name a delegation may carry.
TITLE_CHARS = 80

# What the user told a subagent directly, as far as the agent that started it is shown.
USER_MESSAGES_KEPT = 10
USER_MESSAGE_CHARS = 2_000

# How much of a subagent's final answer the page shows under its card.
RESULT_PREVIEW_CHARS = 8000


def result_preview(text: str) -> str:
    """A subagent's answer for display, cut at RESULT_PREVIEW_CHARS."""
    return text if len(text) <= RESULT_PREVIEW_CHARS else text[:RESULT_PREVIEW_CHARS] + "…"


class AgentControlError(ValueError):
    pass


@dataclass(frozen=True)
class AgentControlConfig:
    # Plane ceiling, not the interactive product default. Root sessions use
    # max_depth=1; durable workers may spawn one more level under this cap.
    max_depth: int = 2
    max_children_per_parent: int = 8
    max_tasks_per_turn: int = 32
    max_stored_tasks: int = 256
    max_concurrent_tasks: int = 8
    # A fuse for runaway loops, not a work allowance: steps are reserved up front, so
    # this must fit every concurrent child at its full budget. Tokens limit the spend.
    max_steps_per_turn: int = 2_000
    max_tokens_per_turn: int = 500_000
    max_result_chars: int = 8_000

    def __post_init__(self) -> None:
        for name, value in self.to_dict().items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise AgentControlError(f"{name} must be a positive integer")
        ceilings = {
            "max_depth": 8,
            "max_children_per_parent": 64,
            "max_tasks_per_turn": 1_000,
            "max_stored_tasks": 10_000,
            "max_concurrent_tasks": 64,
            "max_steps_per_turn": 10_000,
            "max_tokens_per_turn": 50_000_000,
            "max_result_chars": 20_000,
        }
        for name, ceiling in ceilings.items():
            if getattr(self, name) > ceiling:
                raise AgentControlError(f"{name} must not exceed {ceiling}")

    def to_dict(self) -> dict[str, int]:
        return {
            "max_depth": self.max_depth,
            "max_children_per_parent": self.max_children_per_parent,
            "max_tasks_per_turn": self.max_tasks_per_turn,
            "max_stored_tasks": self.max_stored_tasks,
            "max_concurrent_tasks": self.max_concurrent_tasks,
            "max_steps_per_turn": self.max_steps_per_turn,
            "max_tokens_per_turn": self.max_tokens_per_turn,
            "max_result_chars": self.max_result_chars,
        }

    @classmethod
    def from_dict(cls, value: Any) -> AgentControlConfig:
        if not isinstance(value, dict):
            raise AgentControlError("agent control config must be an object")
        defaults = cls()
        return cls(**{
            name: value.get(name, getattr(defaults, name))
            for name in defaults.to_dict()
        })


@dataclass
class AgentTaskRecord:
    id: str
    root_turn_id: str
    parent_id: str | None
    tool_call_id: str
    depth: int
    task: str
    status: AgentTaskStatus
    created_at: float
    # A few words naming the job, for people; the task itself is the child's prompt.
    title: str = ""
    started_at: float | None = None
    ended_at: float | None = None
    child_session_id: str | None = None
    step_budget: int = 0
    steps_used: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    unpriced_requests: int = 0
    result: str = ""
    error: str = ""
    # The stable code of a common failure, for interfaces; the model reads ``error``.
    error_code: str = ""
    error_params: dict[str, str] = field(default_factory=dict)
    cancel_requested: bool = False
    cancel_reason: str = ""
    children: list[str] = field(default_factory=list)
    # The user-defined subagent and the model it ran as, so that it goes on as the same one.
    agent: str = ""
    model: str = ""
    # How often it was given something to do: once by its task, then by each message after it had ended.
    rounds: int = 1
    # What it had used before this round; the budgets of a turn count only what came after.
    earlier_steps: int = 0
    earlier_tokens: int = 0
    # What the user told it directly in this round, which the agent that started it did not hear.
    user_messages: list[str] = field(default_factory=list)
    # What the agent that started it gave it to do in this round, after an earlier one had ended: the
    # result answers this and no longer the task.
    last_message: str = ""
    # Set for one with a directory of its own, whose changes come back by a merge.
    isolated: bool = False
    # A preset of the user's: it is the one for its kind of work in this conversation, not for one job.
    preset: bool = False
    # That directory with its branch and first commit, while it exists.
    worktree: str = ""
    branch: str = ""
    base_commit: str = ""
    changed_files: list[str] = field(default_factory=list)

    @property
    def uncached_tokens(self) -> int:
        return max(0, self.total_tokens - self.cache_read_tokens)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "root_turn_id": self.root_turn_id,
            "parent_id": self.parent_id,
            "tool_call_id": self.tool_call_id,
            "depth": self.depth,
            "task": self.task,
            "title": self.title,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "child_session_id": self.child_session_id,
            "step_budget": self.step_budget,
            "steps_used": self.steps_used,
            "usage": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "cache_read_tokens": self.cache_read_tokens,
                "cache_write_tokens": self.cache_write_tokens,
                "reasoning_tokens": self.reasoning_tokens,
                "cost_usd": self.cost_usd,
                "unpriced_requests": self.unpriced_requests,
            },
            "result": self.result,
            "error": self.error,
            "error_code": self.error_code,
            "error_params": dict(self.error_params),
            "cancel_requested": self.cancel_requested,
            "cancel_reason": self.cancel_reason,
            "children": list(self.children),
            "agent": self.agent,
            "model": self.model,
            "rounds": self.rounds,
            "earlier_steps": self.earlier_steps,
            "earlier_tokens": self.earlier_tokens,
            "user_messages": list(self.user_messages),
            "last_message": self.last_message,
            "isolated": self.isolated,
            "preset": self.preset,
            "worktree": self.worktree,
            "branch": self.branch,
            "base_commit": self.base_commit,
            "changed_files": list(self.changed_files),
        }

    def summary_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "parent_id": self.parent_id,
            "depth": self.depth,
            "task": self.task[:300],
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "child_session_id": self.child_session_id,
            "step_budget": self.step_budget,
            "steps_used": self.steps_used,
            "total_tokens": self.total_tokens,
            "result": self.result[:500],
            "error": self.error[:500],
            "cancel_requested": self.cancel_requested,
            "children": list(self.children),
        }

    @classmethod
    def from_dict(cls, value: Any) -> AgentTaskRecord:
        if not isinstance(value, dict):
            raise AgentControlError("agent task must be an object")
        status = value.get("status")
        if status not in {
            "pending", "running", "completed", "failed", "cancelled", "timed_out"
        }:
            raise AgentControlError("invalid agent task status")
        usage = value.get("usage", {})
        if not isinstance(usage, dict):
            raise AgentControlError("agent task usage must be an object")
        children = value.get("children", [])
        if not isinstance(children, list) or not all(
            isinstance(child, str) for child in children
        ):
            raise AgentControlError("agent task children must be an array of strings")
        parent_id = value.get("parent_id")
        if parent_id is not None and not isinstance(parent_id, str):
            raise AgentControlError("invalid agent task parent_id")
        cancel_requested = value.get("cancel_requested", False)
        if not isinstance(cancel_requested, bool):
            raise AgentControlError("agent task cancel_requested must be a boolean")
        record = cls(
            id=_bounded_string(value.get("id"), "id", 80),
            root_turn_id=_bounded_string(
                value.get("root_turn_id"), "root_turn_id", 180
            ),
            parent_id=parent_id,
            tool_call_id=_bounded_string(
                value.get("tool_call_id", ""), "tool_call_id", 180, allow_empty=True
            ),
            depth=_nonnegative_int(value.get("depth"), "depth"),
            task=_bounded_string(value.get("task"), "task", 4_000),
            title=_bounded_string(value.get("title", ""), "title", TITLE_CHARS, allow_empty=True),
            status=status,
            created_at=_number(value.get("created_at"), "created_at"),
            started_at=_optional_number(value.get("started_at"), "started_at"),
            ended_at=_optional_number(value.get("ended_at"), "ended_at"),
            child_session_id=_optional_string(
                value.get("child_session_id"), "child_session_id", 128
            ),
            step_budget=_nonnegative_int(value.get("step_budget", 0), "step_budget"),
            steps_used=_nonnegative_int(value.get("steps_used", 0), "steps_used"),
            prompt_tokens=_nonnegative_int(
                usage.get("prompt_tokens", 0), "usage.prompt_tokens"
            ),
            completion_tokens=_nonnegative_int(
                usage.get("completion_tokens", 0), "usage.completion_tokens"
            ),
            total_tokens=_nonnegative_int(
                usage.get("total_tokens", 0), "usage.total_tokens"
            ),
            # Older checkpoints predate cache and cost accounting.
            cache_read_tokens=_nonnegative_int(
                usage.get("cache_read_tokens", 0), "usage.cache_read_tokens"
            ),
            cache_write_tokens=_nonnegative_int(
                usage.get("cache_write_tokens", 0), "usage.cache_write_tokens"
            ),
            reasoning_tokens=_nonnegative_int(
                usage.get("reasoning_tokens", 0), "usage.reasoning_tokens"
            ),
            cost_usd=_nonnegative_cost(usage.get("cost_usd", 0.0)),
            # Older usage was never priced: its cost is unknown, not zero.
            unpriced_requests=_nonnegative_int(
                usage.get(
                    "unpriced_requests",
                    int(_nonnegative_int(usage.get("total_tokens", 0), "usage.total_tokens") > 0),
                ),
                "usage.unpriced_requests",
            ),
            result=_bounded_string(
                value.get("result", ""), "result", 20_000, allow_empty=True
            ),
            error=_bounded_string(
                value.get("error", ""), "error", 4_000, allow_empty=True
            ),
            # Sessions saved before the code existed show ``error`` as it is.
            error_code=_bounded_string(value.get("error_code", ""), "error_code", 80, allow_empty=True),
            error_params=_string_map(value.get("error_params", {}), "error_params"),
            cancel_requested=cancel_requested,
            cancel_reason=_bounded_string(
                value.get("cancel_reason", ""),
                "cancel_reason",
                1_000,
                allow_empty=True,
            ),
            children=list(children),
            agent=_bounded_string(value.get("agent", ""), "agent", 200, allow_empty=True),
            model=_bounded_string(value.get("model", ""), "model", 300, allow_empty=True),
            rounds=max(1, _nonnegative_int(value.get("rounds", 1), "rounds")),
            earlier_steps=_nonnegative_int(value.get("earlier_steps", 0), "earlier_steps"),
            earlier_tokens=_nonnegative_int(value.get("earlier_tokens", 0), "earlier_tokens"),
            user_messages=_strings(value.get("user_messages", []), "user_messages"),
            last_message=str(value.get("last_message", "")),
            isolated=value.get("isolated") is True,
            preset=value.get("preset") is True,
            worktree=_bounded_string(value.get("worktree", ""), "worktree", 4_000, allow_empty=True),
            branch=_bounded_string(value.get("branch", ""), "branch", 300, allow_empty=True),
            base_commit=_bounded_string(value.get("base_commit", ""), "base_commit", 80, allow_empty=True),
            changed_files=_strings(value.get("changed_files", []), "changed_files"),
        )
        if record.steps_used > record.step_budget:
            raise AgentControlError("agent task steps_used must not exceed step_budget")
        if (
            record.started_at is not None
            and record.ended_at is not None
            and record.ended_at < record.started_at
        ):
            raise AgentControlError("agent task ended_at must not be earlier than started_at")
        return record


class AgentControlPlane:
    """Session-scoped registry shared by the root Agent and all descendants."""

    def __init__(self, config: AgentControlConfig | None = None) -> None:
        self.config = config or AgentControlConfig()
        self._tasks: dict[str, AgentTaskRecord] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        # Display only: the child's live session while it runs, then a copy of its records.
        self._transcripts: dict[str, Any] = {}
        # Messages a running child has not read yet, and the children that read no more in this round.
        self._messages: dict[str, list[str]] = {}
        self._deaf: set[str] = set()
        self._counter = 0
        self._lock = threading.RLock()
        self._on_change: Callable[[], None] | None = None

    def has_live_tasks(self) -> bool:
        """Whether any child Agent in this session is still pending or running."""
        with self._lock:
            return any(record.status in {"pending", "running"} for record in self._tasks.values())

    def set_on_change(self, callback: Callable[[], None] | None) -> None:
        with self._lock:
            self._on_change = callback

    def begin_task(
        self,
        *,
        root_turn_id: str,
        parent_id: str | None,
        tool_call_id: str,
        depth: int,
        task: str,
        requested_steps: int,
        max_depth: int | None = None,
        title: str = "",
        agent: str = "",
        model: str = "",
        isolated: bool = False,
        preset: bool = False,
    ) -> AgentTaskRecord:
        task = _bounded_string(task, "task", 4_000)
        title = " ".join(str(title or "").split())[:TITLE_CHARS]
        root_turn_id = _bounded_string(root_turn_id, "root_turn_id", 180)
        if requested_steps < 1:
            raise AgentControlError("requested_steps must be > 0")
        depth_limit = min(self.config.max_depth, max_depth or self.config.max_depth)
        if depth < 1 or depth > depth_limit:
            raise AgentControlError(
                f"Child Agent depth={depth} exceeds limit {depth_limit}"
            )

        with self._lock:
            self._prune_history_unlocked(root_turn_id)
            if len(self._tasks) >= self.config.max_stored_tasks:
                raise AgentControlError("Control-plane history has reached the storage limit")
            turn_tasks = [
                record for record in self._tasks.values()
                if record.root_turn_id == root_turn_id
            ]
            if len(turn_tasks) >= self.config.max_tasks_per_turn:
                raise AgentControlError("This turn has reached the child Agent task limit")
            siblings = [
                record for record in turn_tasks if record.parent_id == parent_id
            ]
            if len(siblings) >= self.config.max_children_per_parent:
                raise AgentControlError("This parent has reached the child Agent limit")
            if parent_id is not None:
                parent = self._tasks.get(parent_id)
                if parent is None or parent.root_turn_id != root_turn_id:
                    raise AgentControlError("parent agent task does not exist or is not in this turn")
                if parent.status not in {"pending", "running"}:
                    raise AgentControlError("parent agent task has already terminated")

            allocation = self._allocate_steps_unlocked(turn_tasks, requested_steps)

            self._counter += 1
            task_id = f"a{self._counter:04d}{secrets.token_hex(3)}"
            active_count = sum(
                record.status == "running" for record in self._tasks.values()
            )
            now = time.time()
            status: AgentTaskStatus = (
                "running"
                if active_count < self.config.max_concurrent_tasks
                else "failed"
            )
            record = AgentTaskRecord(
                id=task_id,
                root_turn_id=root_turn_id,
                parent_id=parent_id,
                tool_call_id=str(tool_call_id or "")[:180],
                depth=depth,
                task=task,
                title=title,
                status=status,
                created_at=now,
                started_at=now if status == "running" else None,
                ended_at=now if status == "failed" else None,
                step_budget=allocation if status == "running" else 0,
                error=(
                    "Concurrent child Agent limit reached"
                    if status == "failed" else ""
                ),
                agent=agent,
                model=model,
                isolated=isolated,
                preset=preset,
            )
            self._tasks[task_id] = record
            self._cancel_events[task_id] = threading.Event()
            if parent_id is not None:
                self._tasks[parent_id].children.append(task_id)
        self._notify_change()
        return record

    def _allocate_steps_unlocked(self, turn_tasks: list[AgentTaskRecord], requested: int) -> int:
        used_or_reserved = sum(
            (record.steps_used if record.status in TERMINAL_AGENT_TASK_STATUSES else record.step_budget)
            - record.earlier_steps
            for record in turn_tasks
        )
        available = self.config.max_steps_per_turn - used_or_reserved
        if available < 1:
            raise AgentControlError("This turn's shared child-Agent step budget is exhausted")
        return min(requested, available)

    def reopen_task(self, task_id: str, *, root_turn_id: str, requested_steps: int, model: str = "") -> AgentTaskRecord:
        """Let a delegation that ended go on under the same id, on the budgets of the turn that asks for it."""
        with self._lock:
            record = self._require(task_id)
            if record.parent_id is not None:
                raise AgentControlError("only an agent started by the main conversation can be given more work")
            if record.status not in TERMINAL_AGENT_TASK_STATUSES:
                raise AgentControlError(f"agent task {task_id} is still running")
            root_turn_id = root_turn_id or record.root_turn_id
            if sum(item.status == "running" for item in self._tasks.values()) >= self.config.max_concurrent_tasks:
                raise AgentControlError("Concurrent child Agent limit reached")
            family, waiting = [record], list(record.children)
            while waiting:
                child = self._require(waiting.pop())
                family.append(child)
                waiting += child.children
            others = [
                item for item in self._tasks.values()
                if item.root_turn_id == root_turn_id and item not in family
            ]
            again = [item for item in family if item.root_turn_id == root_turn_id]
            allocation = self._allocate_steps_unlocked([*others, *again], requested_steps)
            for item in family:
                if item.root_turn_id != root_turn_id:
                    item.root_turn_id = root_turn_id
                    item.earlier_steps, item.earlier_tokens = item.steps_used, item.uncached_tokens
            record.status, record.started_at, record.ended_at = "running", time.time(), None
            record.step_budget = record.steps_used + allocation
            record.rounds += 1
            record.model = model or record.model
            record.result = record.error = record.error_code = record.cancel_reason = record.last_message = ""
            record.error_params, record.user_messages = {}, []
            record.cancel_requested = False
            self._cancel_events[task_id] = threading.Event()
            self._deaf.discard(task_id)
        self._notify_change()
        return record

    def cancel_event(self, task_id: str) -> threading.Event:
        with self._lock:
            self._require(task_id)
            return self._cancel_events[task_id]

    def send_message(self, task_id: str, text: str, *, by_user: bool = False) -> bool:
        """Leave a message for a running child. False when it reads no more and has to be reopened."""
        with self._lock:
            record = self._require(task_id)
            if record.status in TERMINAL_AGENT_TASK_STATUSES or task_id in self._deaf:
                return False
            self._messages.setdefault(task_id, []).append(text)
            if by_user:
                self._note_user_message_unlocked(record, text)
        self._notify_change()
        return True

    def note_next_round(self, task_id: str, text: str, *, by_user: bool = False, title: str = "") -> None:
        """What an agent that goes on was given to do."""
        with self._lock:
            record = self._require(task_id)
            if by_user:
                self._note_user_message_unlocked(record, text)
            else:
                record.last_message = text[:USER_MESSAGE_CHARS]
                record.title = " ".join(title.split())[:TITLE_CHARS] or record.title
        self._notify_change()

    @staticmethod
    def _note_user_message_unlocked(record: AgentTaskRecord, text: str) -> None:
        record.user_messages = [*record.user_messages, text[:USER_MESSAGE_CHARS]][-USER_MESSAGES_KEPT:]

    def message_waiting(self, task_id: str) -> bool:
        with self._lock:
            return bool(self._messages.get(task_id))

    def take_messages(self, task_id: str, *, last: bool = False) -> list[str]:
        """What it was told since it last looked. With ``last`` and nothing there, it hears no more in this round."""
        with self._lock:
            messages = self._messages.pop(task_id, [])
            if last and not messages:
                self._deaf.add(task_id)
            return messages

    def stop_listening(self, task_id: str) -> int:
        """It reads no more in this round. Returns how many messages stay for the next one."""
        with self._lock:
            self._deaf.add(task_id)
            return len(self._messages.get(task_id) or ())

    def set_worktree(
        self, task_id: str, *, path: str = "", branch: str = "", base_commit: str = "", changed_files: list[str] | None = None,
    ) -> AgentTaskRecord:
        with self._lock:
            record = self._require(task_id)
            record.worktree, record.branch, record.base_commit = path, branch, base_commit
            record.changed_files = list(changed_files or ())
        self._notify_change()
        return record

    def bind_child_session(self, task_id: str, session_id: str) -> None:
        with self._lock:
            record = self._require(task_id)
            record.child_session_id = str(session_id)[:128]
        self._notify_change()

    def add_usage(
        self,
        task_id: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        *,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
        cost_usd: float = 0.0,
        unpriced_requests: int = 0,
        steps_used: int | None = None,
    ) -> None:
        with self._lock:
            record = self._require(task_id)
            if steps_used is not None and record.status not in TERMINAL_AGENT_TASK_STATUSES:
                record.steps_used = max(record.steps_used, min(int(steps_used), record.step_budget))
            record.cache_write_tokens += max(0, int(cache_write_tokens))
            record.reasoning_tokens += max(0, int(reasoning_tokens))
            record.prompt_tokens += max(0, int(prompt_tokens))
            record.completion_tokens += max(0, int(completion_tokens))
            record.total_tokens += max(0, int(total_tokens))
            record.cache_read_tokens += max(0, int(cache_read_tokens))
            record.cost_usd += max(0.0, float(cost_usd))
            record.unpriced_requests += max(0, int(unpriced_requests))
            # Cache reads are the same context sent again each step; counting them
            # would end a long read-only task after a handful of cheap calls.
            turn_total = sum(
                max(0, item.uncached_tokens - item.earlier_tokens) for item in self._tasks.values()
                if item.root_turn_id == record.root_turn_id
            )
            if turn_total >= self.config.max_tokens_per_turn:
                self._request_cancel_turn_unlocked(
                    record.root_turn_id,
                    "This turn's shared child-Agent token budget is exhausted",
                )
        self._notify_change()

    def finish_task(
        self,
        task_id: str,
        *,
        status: AgentTaskStatus,
        steps_used: int,
        result: str = "",
        error: str = "",
        error_code: str = "",
        error_params: dict[str, str] | None = None,
    ) -> AgentTaskRecord:
        if status not in TERMINAL_AGENT_TASK_STATUSES:
            raise AgentControlError("finish_task requires a terminal status")
        with self._lock:
            record = self._require(task_id)
            if record.status in TERMINAL_AGENT_TASK_STATUSES and record.ended_at is not None:
                return record
            record.status = status
            record.ended_at = time.time()
            record.steps_used = max(0, min(int(steps_used), record.step_budget))
            record.result = str(result)[: self.config.max_result_chars]
            record.error = str(error)[:4_000]
            record.error_code = str(error_code)[:80]
            record.error_params = {str(key): str(value) for key, value in (error_params or {}).items()}
            if status in {"cancelled", "timed_out"}:
                record.cancel_requested = True
                record.cancel_reason = record.cancel_reason or record.error
        self._notify_change()
        return record

    def request_cancel(self, task_id: str, reason: str) -> None:
        with self._lock:
            record = self._require(task_id)
            self._request_cancel_subtree_unlocked(record.id, str(reason)[:1_000])
        self._notify_change()

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            current = self._tasks.get(task_id)
            while current is not None:
                event = self._cancel_events.get(current.id)
                if current.cancel_requested or (event is not None and event.is_set()):
                    return True
                current = (
                    self._tasks.get(current.parent_id)
                    if current.parent_id is not None else None
                )
            return False

    def cancellation_reason(self, task_id: str) -> str:
        with self._lock:
            current = self._tasks.get(task_id)
            while current is not None:
                if current.cancel_requested:
                    return current.cancel_reason or "agent task cancelled"
                current = (
                    self._tasks.get(current.parent_id)
                    if current.parent_id is not None else None
                )
            return ""

    def get(self, task_id: str) -> AgentTaskRecord:
        with self._lock:
            return AgentTaskRecord.from_dict(self._require(task_id).to_dict())

    def tree(self, root_turn_id: str | None = None) -> list[dict[str, Any]]:
        return self._build_tree(root_turn_id, compact=False)

    def tree_summary(
        self, root_turn_id: str | None = None
    ) -> list[dict[str, Any]]:
        return self._build_tree(root_turn_id, compact=True)

    def _build_tree(
        self,
        root_turn_id: str | None,
        *,
        compact: bool,
    ) -> list[dict[str, Any]]:
        with self._lock:
            records = [
                AgentTaskRecord.from_dict(record.to_dict())
                for record in self._tasks.values()
                if root_turn_id is None or record.root_turn_id == root_turn_id
            ]
        by_id = {record.id: record for record in records}

        def node(record: AgentTaskRecord) -> dict[str, Any]:
            value = record.summary_dict() if compact else record.to_dict()
            value["children"] = [
                node(by_id[child_id])
                for child_id in record.children if child_id in by_id
            ]
            return value

        return [
            node(record) for record in records
            if record.parent_id is None or record.parent_id not in by_id
        ]

    def _prune_history_unlocked(self, current_turn_id: str) -> None:
        overflow = len(self._tasks) - self.config.max_stored_tasks + 1
        if overflow <= 0:
            return
        groups: dict[str, list[AgentTaskRecord]] = {}
        for record in self._tasks.values():
            if record.root_turn_id != current_turn_id:
                groups.setdefault(record.root_turn_id, []).append(record)
        candidates = sorted(
            (
                records for records in groups.values()
                if all(
                    record.status in TERMINAL_AGENT_TASK_STATUSES
                    for record in records
                )
            ),
            key=lambda records: min(record.created_at for record in records),
        )
        removed = 0
        for records in candidates:
            for record in records:
                self._tasks.pop(record.id, None)
                self._cancel_events.pop(record.id, None)
                self._transcripts.pop(record.id, None)
                self._messages.pop(record.id, None)
                self._deaf.discard(record.id)
                removed += 1
            if removed >= overflow:
                break

    def attach_transcript(self, task_id: str, source: Any) -> None:
        """Point a delegation at what it did: its live session, or a copy once it ends."""
        with self._lock:
            self._require(task_id)
            self._transcripts[task_id] = source
            self._trim_transcripts_unlocked()

    def transcript(self, task_id: str) -> Any | None:
        with self._lock:
            return self._transcripts.get(task_id)

    def transcripts(self) -> dict[str, Any]:
        """Every kept transcript by task id, for saving."""
        with self._lock:
            return dict(self._transcripts)

    def _trim_transcripts_unlocked(self) -> None:
        overflow = len(self._transcripts) - TRANSCRIPTS_KEPT
        if overflow <= 0:
            return
        finished = sorted(
            (
                task_id for task_id in self._transcripts
                if task_id not in self._tasks
                or self._tasks[task_id].status in TERMINAL_AGENT_TASK_STATUSES
            ),
            key=lambda task_id: self._tasks[task_id].created_at if task_id in self._tasks else 0.0,
        )
        for task_id in finished[:overflow]:
            self._transcripts.pop(task_id, None)

    def below(self, task_id: str) -> AgentControlPlane:
        """The delegations a task made, as the registry of a session of its own."""
        plane = AgentControlPlane(self.config)
        with self._lock:
            top = self._require(task_id)
            waiting = list(top.children)
            while waiting:
                record = self._tasks.get(waiting.pop(0))
                if record is None:
                    continue
                waiting += record.children
                copy = AgentTaskRecord.from_dict(record.to_dict())
                copy.depth -= top.depth
                copy.children = [child for child in copy.children if child in self._tasks]
                if copy.parent_id == task_id:
                    copy.parent_id = None
                plane._tasks[copy.id] = copy
                plane._cancel_events[copy.id] = threading.Event()
                if copy.id in self._transcripts:
                    plane._transcripts[copy.id] = self._transcripts[copy.id]
            plane._counter = self._counter
        return plane

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "config": self.config.to_dict(),
                "counter": self._counter,
                "tasks": [record.to_dict() for record in self._tasks.values()],
            }

    @classmethod
    def from_snapshot(
        cls,
        value: Any,
        *,
        mark_interrupted: bool = False,
    ) -> AgentControlPlane:
        if value in (None, {}):
            return cls()
        if not isinstance(value, dict):
            raise AgentControlError("agent control snapshot must be an object")
        config = AgentControlConfig.from_dict(value.get("config", {}))
        # Sessions saved under the old, lower step fuse would keep refusing children.
        plane = cls(replace(config, max_steps_per_turn=max(
            config.max_steps_per_turn, AgentControlConfig.max_steps_per_turn,
        )))
        counter = _nonnegative_int(value.get("counter", 0), "counter")
        rows = value.get("tasks", [])
        if not isinstance(rows, list):
            raise AgentControlError("agent control tasks must be an array")
        if len(rows) > 10_000:
            raise AgentControlError("agent control tasks exceed the snapshot limit")
        with plane._lock:
            plane._counter = counter
            for row in rows:
                record = AgentTaskRecord.from_dict(row)
                if record.id in plane._tasks:
                    raise AgentControlError(f"duplicate agent task id: {record.id}")
                if mark_interrupted and record.status in {"pending", "running"}:
                    record.status = "failed"
                    record.ended_at = time.time()
                    record.error = (
                        "Child Agent interrupted by process restart; "
                        "execution result is unknown, verify the workspace"
                    )
                    record.cancel_requested = True
                    record.cancel_reason = "process_restart"
                plane._tasks[record.id] = record
                plane._cancel_events[record.id] = threading.Event()
                if record.cancel_requested:
                    plane._cancel_events[record.id].set()
            plane._validate_tree_unlocked()
        return plane

    def _validate_tree_unlocked(self) -> None:
        for record in self._tasks.values():
            if record.parent_id is None and record.depth != 1:
                raise AgentControlError("root agent task depth must be 1")
            if len(set(record.children)) != len(record.children):
                raise AgentControlError(f"agent task {record.id} has duplicate children")
            for child_id in record.children:
                child = self._tasks.get(child_id)
                if child is None:
                    raise AgentControlError(
                        f"agent task {record.id} references missing child {child_id}"
                    )
                if child.parent_id != record.id:
                    raise AgentControlError("agent task parent/children links are inconsistent")
                if child.root_turn_id != record.root_turn_id:
                    raise AgentControlError("parent and child agent tasks belong to different root turns")
                if child.depth != record.depth + 1:
                    raise AgentControlError("parent and child agent task depths are not consecutive")
            if record.parent_id is not None:
                parent = self._tasks.get(record.parent_id)
                if parent is None or record.id not in parent.children:
                    raise AgentControlError("agent task is missing its back-reference from the parent")

            seen: set[str] = set()
            current: AgentTaskRecord | None = record
            while current is not None:
                if current.id in seen:
                    raise AgentControlError("agent task tree contains a cycle")
                seen.add(current.id)
                current = (
                    self._tasks.get(current.parent_id)
                    if current.parent_id is not None else None
                )

    def _request_cancel_turn_unlocked(self, root_turn_id: str, reason: str) -> None:
        for record in self._tasks.values():
            if (
                record.root_turn_id == root_turn_id
                and record.status in {"pending", "running"}
            ):
                record.cancel_requested = True
                record.cancel_reason = reason
                self._cancel_events[record.id].set()

    def _request_cancel_subtree_unlocked(self, task_id: str, reason: str) -> None:
        record = self._require(task_id)
        if record.status in {"pending", "running"}:
            record.cancel_requested = True
            record.cancel_reason = reason
            self._cancel_events[task_id].set()
        for child_id in record.children:
            self._request_cancel_subtree_unlocked(child_id, reason)

    def _require(self, task_id: str) -> AgentTaskRecord:
        record = self._tasks.get(task_id)
        if record is None:
            raise AgentControlError(f"Unknown agent task: {task_id}")
        return record

    def _notify_change(self) -> None:
        with self._lock:
            callback = self._on_change
        if callback is not None:
            try:
                callback()
            except Exception:
                logger.debug("control-plane on_change callback failed", exc_info=True)


def _bounded_string(
    value: Any,
    field: str,
    max_chars: int,
    *,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise AgentControlError(f"{field} must be a string")
    cleaned = value.strip()
    if len(cleaned) > max_chars:
        raise AgentControlError(f"{field} must not exceed {max_chars} characters")
    return cleaned


def _optional_string(value: Any, field: str, max_chars: int) -> str | None:
    if value is None:
        return None
    return _bounded_string(value, field, max_chars)


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise AgentControlError(f"{field} must be a non-negative integer")
    return value


def _strings(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise AgentControlError(f"agent task {name} must be an array of strings")
    return list(value)


def _string_map(value: Any, name: str) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(item, str) for key, item in value.items()
    ):
        raise AgentControlError(f"agent task {name} must map strings to strings")
    return dict(value)


def _nonnegative_cost(value: Any) -> float:
    cost = _number(value, "usage.cost_usd")
    if cost < 0:
        raise AgentControlError("usage.cost_usd must not be negative")
    return cost


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AgentControlError(f"{field} must be a number")
    return float(value)


def _optional_number(value: Any, field: str) -> float | None:
    return None if value is None else _number(value, field)
