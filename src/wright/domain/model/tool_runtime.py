"""Runtime context supplied to one concrete tool invocation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import RLock
from typing import TYPE_CHECKING, Any

from ..gateway.tool_capabilities import ToolCapabilities
from ..policy.permission.scope import AccessScope

if TYPE_CHECKING:
    from ..gateway.execution import ExecutionPath
    from ..gateway.publisher import AuthorizedPublicationPort
    from ..gateway.runtime_protocols import (
        AuthorizedExecutionPort,
        AuthorizedNetworkPort,
    )
    from .session import ToolExecutionRecord


class ToolCancelledError(RuntimeError):
    """工具观察到取消信号后主动退出。"""


@dataclass(frozen=True)
class LastRequest:
    """What the model had in front of it when it made the calls that run now."""

    # Calls whose results it could read in full, not folded away or summarized.
    shown_calls: frozenset[str] = frozenset()
    # About how many tokens each result may take so that all of this reply's fit; None when unknown.
    result_tokens: int | None = None


@dataclass
class ToolRuntime:
    """执行器传给具体工具的运行期上下文。"""

    tool_name: str = ""
    tool_call_id: str = ""
    capabilities: ToolCapabilities | None = None
    # Bound per invocation; None when the tool did not request the capability.
    execution: AuthorizedExecutionPort | None = None
    network: AuthorizedNetworkPort | None = None
    publication: AuthorizedPublicationPort | None = None
    access_scope: AccessScope | None = None
    lifecycle: Any = None
    scratch_lock: RLock = field(default_factory=RLock, repr=False)
    scratch: dict[str, Any] = field(default_factory=dict)
    emit_output: Callable[[str], None] | None = None
    emit_progress: Callable[[dict[str, Any]], None] | None = None
    cancellation_check: Callable[[], bool] | None = None
    cancellation_reason: Callable[[], str] | None = None
    # True while a message from the user waits to join this turn.
    message_check: Callable[[], bool] | None = None
    # None for callers without a model, such as tests: every earlier result counts as shown.
    last_request: LastRequest | None = None
    # The session's successful calls on one file, oldest first; they outlive ``scratch``.
    earlier_file_calls: Callable[[ExecutionPath], list[ToolExecutionRecord]] | None = None
    # How a person reads a path. Only a name: it also works before the call is approved, and grants nothing.
    path_name: Callable[[ExecutionPath], str] | None = None
    allow_background_tasks: bool = True
    # Optional session change journal. Infrastructure calls it; it does not
    # import the application package.
    file_journal: Any = None

    def is_cancelled(self) -> bool:
        return bool(self.cancellation_check and self.cancellation_check())

    def user_message_waiting(self) -> bool:
        """A tool that only waits should return, so the model reads the message now."""
        return bool(self.message_check and self.message_check())

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled():
            raise ToolCancelledError(f"{self.tool_name or 'tool'} cancelled")

    def get_cancellation_reason(self) -> str:
        return self.cancellation_reason() if self.cancellation_reason else ""
