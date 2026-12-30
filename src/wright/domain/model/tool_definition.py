"""Model-facing description of a callable tool."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from .tool import ToolAccess

if TYPE_CHECKING:
    from ..gateway.execution import ExecutionPath
    from ..gateway.runtime_types import FileMetadata
    from .publication import PublicationRequest
    from .tool import ToolResult
    from .tool_runtime import ToolRuntime


TimeoutOwner = Literal["executor", "tool"]
ExecutionRole = Literal["root", "child", "durable"]

# Which execution roles may receive a tool. The default is root only, so a
# new tool never reaches an isolated child or an unattended durable run
# unless its definition says so.
ROOT_ONLY: frozenset[ExecutionRole] = frozenset({"root"})
ALL_ROLES: frozenset[ExecutionRole] = frozenset({"root", "child", "durable"})


def _not_concurrency_safe(args: dict[str, Any]) -> bool:
    """新工具默认排他执行；必须显式声明才允许进入并发批。"""
    del args
    return False


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    call: Callable[[dict[str, Any], Any], ToolResult]
    access_descriptor: Callable[[dict[str, Any]], ToolAccess] = (
        lambda args: ToolAccess.unknown()
    )
    is_concurrency_safe: Callable[[dict[str, Any]], bool] = _not_concurrency_safe
    requires_user_interaction: bool = False
    timeout_owner: TimeoutOwner = "executor"
    # The argument that names the folder a call runs in, for a tool that has one.
    cwd_argument: str = ""
    execution_timeout: float | None = None
    expose_to_model: bool = True
    # Delays schema exposure until tool_search activates the tool.
    # Registration, permission checks, and any startup (for example an MCP
    # connection) are separate and are not deferred by this flag.
    defer_to_model: bool = False
    # A deferred tool without a stub is not in the schema list at all: only
    # tool_search names it, and it runs through call_tool. For rarely used
    # families, where a stub on every request costs more than it helps.
    stub_to_model: bool = True
    # Skills disclosure is request-scoped, so the loader is omitted from the
    # frozen system-prompt tool list.
    list_in_system_prompt: bool = True
    # The MCP server it came from. The name alone does not always tell two servers apart.
    server: str = ""
    source: str = "builtin"
    roles: frozenset[ExecutionRole] = ROOT_ONLY
    required_capabilities: frozenset[str] = frozenset()
    approval_details: Callable[[dict, str], dict] | None = None
    # File edits: the change as a diff, from the arguments, the resolved path, the
    # state of the file and what the session knows of it. Shown to whoever is asked
    # to allow it. A result instead of a diff says why the call would fail: then
    # nobody is asked. The runtime has no permits yet, so no file can be opened.
    proposed_change: Callable[
        [dict[str, Any], ExecutionPath, FileMetadata, ToolRuntime], dict[str, Any] | ToolResult] | None = None
    # Pushes and pull requests: what the arguments ask for. Wright resolves it
    # against the repository before the approval, which shows the result.
    publication_request: Callable[[dict[str, Any]], PublicationRequest] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }

    def describe_access(self, arguments: dict[str, Any]) -> ToolAccess:
        """Describe this invocation without performing a side effect."""

        return self.access_descriptor(dict(arguments))


