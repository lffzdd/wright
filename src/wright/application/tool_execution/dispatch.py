"""Tool dispatch application service.

Coordinates tool invocation preparation, schema validation, lifecycle hooks,
permission resolution, authorization persistence, concurrency analysis, and
delegates execution of prepared batches to an IToolExecutor infrastructure engine.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, replace
from pathlib import Path

from wright.application.permission.workflow import AuthorizationWorkflow

from ...core.logger import get_logger
from ...domain.gateway.runtime_protocols import (
    AuthorizedExecutionPort,
    ExecutionBackend,
)
from ...domain.gateway.runtime_types import ExecutionPath
from ...domain.gateway.tool_executor import IToolExecutor
from ...domain.model.agent import CapabilitySnapshot
from ...domain.model.mcp import mcp_server_of, mcp_tool_enabled
from ...domain.model.memory import EgressHit, EgressVerdict
from ...domain.model.publication import PublicationError
from ...domain.model.session import ToolExecutionRecord
from ...domain.model.session.side import is_side_session
from ...domain.model.tool import (
    ToolCall,
    ToolExecutionOutcome,
    ToolResult,
)
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import AGENT_WORK_TOOLS, SPAWN_AGENT
from ...domain.model.tool_runtime import (
    LastRequest,
    ToolCancelledError,
    ToolRuntime,
)
from ...domain.policy import (
    AccessScope,
    CallWouldFail,
    InvocationIdentity,
    PermissionApprovalHandler,
    PermissionPolicy,
    PermissionResolution,
    PermissionSubject,
)
from ...domain.policy.memory import describe_verdict
from ..workspace.modes import mode_blocked_message, tool_visible
from .capabilities import CapabilityAssembly
from .executor import ConcurrentToolExecutor
from .publication import publication_subject
from .tool_search import (
    CALL_TOOL_NAME,
    reachable_by_call_tool,
    unavailable_tool_result,
    unwrap_call_tool,
    with_schema_hint,
)
from .validation import (
    intended_tool,
    validate_model_call,
    validate_tool_arguments,
    with_intended_tool,
)

logger = get_logger(__name__)


@dataclass
class PreparedInvocation:
    """A permission-committed call ready for execution.

    Preparation owns schema/hooks, permission resolution, approval and
    authorization persistence. Worker threads receive only this immutable-in-
    practice execution plan; they never ask for approval or reread policy.
    """

    original_call: ToolCall
    call: ToolCall
    tool: Tool
    final_arguments: dict
    resolution: PermissionResolution
    cwd: ExecutionPath
    access_scope: AccessScope
    concurrency_safe: bool
    approval_wait_ms: float
    effective_timeout: float
    local_cancel: threading.Event
    runtime: ToolRuntime
    # Bound to this invocation; None when nothing was granted.
    execution: AuthorizedExecutionPort | None = None
    before_execute: Callable[[], None] | None = None
    permission_audit: dict | None = None


# Where a refusal came from the question itself, not from a rule.
_ASKED = frozenset({"approval", "approval_error", "invalid_choice", "no_interaction"})


def _private_memory(verdict: EgressVerdict) -> dict[str, object]:
    """What the check found, for the person who decides whether it may be sent."""
    real = [hit for hit in verdict.hits if hit.reason not in ("check_failed", "judge_unavailable")]
    shared = all(hit.level == "shared_rules" for hit in real)
    found = ", ".join(f"“{snippet}”" for snippet in dict.fromkeys(hit.snippet for hit in real[:6]))
    code = "permission.memory_shared_rules" if shared else "permission.memory_egress"
    return {
        "code": code if real else "permission.memory_unchecked",
        "params": {"found": found} if real else {},
    }


def _egress_data(verdict: EgressVerdict) -> dict[str, object]:
    return {"reason_code": "memory.egress_" + verdict.action, "egress": [hit.to_dict() for hit in verdict.hits]}


class ToolDispatchService:
    """Application service for gating, preparing, and scheduling tool executions."""

    def __init__(
        self,
        tool_registry: dict[str, Tool],
        assembly: CapabilityAssembly,
        tool_timeout: float = 30,
        on_command_output: Callable[[str], None] | None = None,
        on_tool_output: Callable[[str, str], None] | None = None,
        on_progress: Callable[[dict], None] | None = None,
        permission_policy: PermissionPolicy | None = None,
        permission_approval_handler: PermissionApprovalHandler | None = None,
        permission_workflow: AuthorizationWorkflow | None = None,
        session=None,
        cancellation_check: Callable[[], bool] | None = None,
        allow_background_tasks: bool = True,
        lifecycle=None,
        capability_snapshot: CapabilitySnapshot | None = None,
        execution_journal=None,
        executor: IToolExecutor | None = None,
    ):
        if tool_timeout <= 0:
            raise ValueError("tool_timeout must be > 0")
        self.tool_registry = tool_registry
        # Names the model was offered in the current request. The runner sets
        # it per turn; ``None`` (direct callers and tests) skips the check.
        self.model_callable_names: frozenset[str] | None = None
        self.capability_snapshot = capability_snapshot
        self.execution_journal = execution_journal
        self._active_step_id = ""
        self.tool_timeout = tool_timeout
        self.session = session
        self.permission_workflow = permission_workflow or AuthorizationWorkflow(
            permission_policy or PermissionPolicy(),
            permission_approval_handler,
        )
        self._apply_assembly(assembly)
        self.cancellation_check = cancellation_check
        # The runner sets it for an agent that takes messages during a turn.
        self.message_check: Callable[[], bool] | None = None
        # The runner sets it: the request the model answered with the calls being run.
        self.last_request: Callable[[], LastRequest | None] | None = None
        # Set for a side conversation: whether something else works in the directory right now.
        self.works_beside: Callable[[], bool] = lambda: False
        self.on_tool_output = on_tool_output
        self._allow_background_tasks = allow_background_tasks
        self.lifecycle = lifecycle
        self.runtime = ToolRuntime(
            capabilities=self.capabilities,
            emit_output=on_command_output,
            emit_progress=on_progress,
            allow_background_tasks=allow_background_tasks,
            lifecycle=lifecycle,
            earlier_file_calls=self._earlier_file_calls,
        )
        if session is not None and getattr(session, "workspace_dir", None) and getattr(session, "records_changes", True):
            from ..workspace.journal import SessionChangeJournal

            self.runtime = replace(
                self.runtime,
                file_journal=SessionChangeJournal(session),
            )
        # What hooks answered to the question of approval, by call.
        self._hook_answers: dict[str, tuple[str, str]] = {}
        self.executor = executor or ConcurrentToolExecutor(journal=execution_journal)

    def replace_tools(self, tools: list[Tool], snapshot: CapabilitySnapshot) -> None:
        """Serve another tool list from the next batch on. Call it between batches only."""
        self.tool_registry = {tool.name: tool for tool in tools}
        self.capability_snapshot = snapshot
        self.runtime = replace(
            self.runtime, allow_background_tasks=self._allow_background_tasks and snapshot.profile.allow_background_tasks,
        )

    def bind_run(
        self,
        assembly: CapabilityAssembly,
    ) -> None:
        """Install a freshly assembled capability view for the selected Run."""
        self._active_step_id = ""
        self._apply_assembly(assembly)
        self.runtime = replace(
            self.runtime,
            capabilities=self.capabilities,
        )

    def _apply_assembly(self, assembly: CapabilityAssembly) -> None:
        self.capabilities = assembly.capabilities
        self._execution_backend = assembly.backend
        self.workspace_dir = assembly.workspace_dir
        self.cwd_provider = assembly.cwd_provider
        self.permissions = assembly.permissions
        self.egress_guard = getattr(assembly, "egress_guard", None)

    @property
    def backend(self) -> ExecutionBackend:
        return self._execution_backend

    def bind_step(self, step_id: str) -> None:
        """Associate the next batch of tool intents with one ModelStep."""
        self._active_step_id = str(step_id or "")[:300]
        if hasattr(self.executor, "bind_step"):
            self.executor.bind_step(self._active_step_id)

    def _emit_lifecycle(self, event: str, payload: dict):
        if self.lifecycle is None:
            return None
        return self.lifecycle.emit(
            event,
            payload,
            agent_task_id=self.capabilities.scope.agent_task_id,
            root_turn_id=self.capabilities.scope.root_turn_id,
        )

    def intended_name(self, call: ToolCall) -> str:
        """The tool a call is for: its own name, or another when only that one can be meant."""
        named, offered = self.tool_registry.get(call.name), self.model_callable_names
        if named is None or (offered is not None and call.name not in offered):
            return call.name
        found = intended_tool(named, call.arguments, (
            tool for tool in self.tool_registry.values()
            if (offered is None or tool.name in offered) and tool_visible(tool.name, self.session)
        ))
        return found.name if found is not None else call.name

    def _prepare_tool_call(
        self, tool_call: ToolCall
    ) -> tuple[ToolCall, ToolResult | None]:
        """Run schema + pre-tool hooks before concurrency is classified.

        The returned call is an execution-only copy. Session has already
        recorded the model's original input, so hook rewrites remain observable
        without mutating history.
        """
        offered = self.model_callable_names
        if offered is not None and tool_call.name not in offered:
            disabled = self._mcp_disabled_result(tool_call.name)
            if disabled is not None:
                return tool_call, disabled
            # A model may call by name what it can reach through call_tool.
            # It means the same call, and the same checks follow.
            if CALL_TOOL_NAME not in offered or not reachable_by_call_tool(tool_call.name, self.tool_registry):
                return tool_call, unavailable_tool_result(tool_call.name)
        if tool_call.name == CALL_TOOL_NAME:
            # Everything below (mode, MCP state, capability, schema, hooks,
            # permission) applies to the tool call_tool stands for.
            tool_call, unwrap_error = unwrap_call_tool(tool_call, self.tool_registry, offered)
            if unwrap_error is not None:
                return tool_call, unwrap_error
        tool = self.tool_registry.get(tool_call.name)
        if tool is None:
            return tool_call, ToolResult.fail(
                f"Unknown tool: {tool_call.name}", code="error.tool_unknown", params={"tool": tool_call.name},
            )
        if not tool_visible(tool.name, self.session):
            return tool_call, ToolResult.fail(
                mode_blocked_message(tool.name, self.session),
                data={"reason_code": "permission.ask_denied"},
            )
        if tool.name in AGENT_WORK_TOOLS and self.session is not None and is_side_session(self.session.session_id):
            return tool_call, ToolResult.fail(
                "Subagents are not available in a side conversation. Look it up yourself.",
                code="error.side_no_subagents",
            )
        disabled = self._mcp_disabled_result(tool.name)
        if disabled is not None:
            return tool_call, disabled
        if self.capability_snapshot is not None and tool_call.name not in self.capability_snapshot.names:
            return tool_call, ToolResult.fail(
                f"Capability is not authorized for this Run: {tool_call.name}"
            )
        validation_error = validate_model_call(tool, tool_call.arguments)
        if validation_error is not None:
            # Validation uses the real schema, never the stub the model saw.
            offered_tools = [
                other for other in self.tool_registry.values()
                if other is not tool and (offered is None or other.name in offered)
            ]
            hinted = with_intended_tool(validation_error, tool_call.arguments, offered_tools)
            return tool_call, with_schema_hint(tool, hinted)

        arguments = dict(tool_call.arguments)
        hook_decision = self._emit_lifecycle(
            "pre_tool_use",
            {
                "tool_name": tool_call.name,
                "tool_call_id": tool_call.id,
                "arguments": arguments,
                "cwd": str(self._cwd_of(tool, arguments)),
            },
        )
        if hook_decision is not None:
            if hook_decision.decision == "deny":
                return tool_call, ToolResult.fail(
                    f"Hook denied: {hook_decision.reason}",
                    data={
                        "hook": {
                            "decision": "deny",
                            "reason": hook_decision.reason,
                        }
                    },
                )
            if hook_decision.permission:
                self._hook_answers[tool_call.id] = (hook_decision.permission, hook_decision.reason)
            if hook_decision.updated_input is not None:
                arguments = dict(hook_decision.updated_input)
                updated_validation_error = validate_tool_arguments(tool, arguments)
                if updated_validation_error is not None:
                    return (
                        ToolCall(tool_call.name, arguments, tool_call.id),
                        updated_validation_error,
                    )
        return ToolCall(tool_call.name, arguments, tool_call.id), None

    def _mcp_disabled_result(self, name: str) -> ToolResult | None:
        if mcp_tool_enabled(name, getattr(self.session, "disabled_mcp_servers", ())):
            return None
        server = mcp_server_of(name, self.session.disabled_mcp_servers)
        return ToolResult.fail(
            f"MCP server {server!r} is turned off for this conversation",
            data={"reason_code": "mcp.server_disabled"},
            code="error.mcp_server_off", params={"server": server},
        )

    def _access_scope(self) -> AccessScope:
        if self._managed_permissions():
            return self.permissions.snapshot(self.session).scope
        return self.permissions.sessionless_scope(self.workspace_dir)

    def _managed_permissions(self) -> bool:
        return self.permissions is not None and self.session is not None

    def _runtime_for_preparation(
        self,
        tool: Tool,
        tool_call: ToolCall,
        local_cancel: threading.Event,
        scope: AccessScope,
    ) -> ToolRuntime:
        return replace(
            self.runtime,
            tool_name=tool_call.name,
            tool_call_id=tool_call.id,
            capabilities=self.capabilities.restricted(tool.required_capabilities),
            access_scope=scope,
            path_name=self._execution_backend.display_path if self._execution_backend is not None else None,
            cancellation_check=lambda: local_cancel.is_set()
            or bool(self.cancellation_check and self.cancellation_check()),
            message_check=self.message_check,
            last_request=self.last_request() if self.last_request is not None else None,
            cancellation_reason=lambda: (
                "timeout"
                if local_cancel.is_set()
                else (
                    "parent_cancelled"
                    if self.cancellation_check and self.cancellation_check()
                    else ""
                )
            ),
            emit_output=(
                (lambda line: self.on_tool_output(tool_call.id, line))
                if self.on_tool_output is not None
                else self.runtime.emit_output
            ),
        )

    def _egress_check(self, call: ToolCall, tool: Tool) -> EgressVerdict | ToolResult | None:
        """Hold calls that would carry private memory off the machine (docs/architecture/memory.md).

        Runs before permission so a refused call never asks for a second
        approval. Any failure here holds the call instead of letting it pass.
        """
        guard = self.egress_guard
        if guard is None:
            return None
        cwd = self._cwd_of(tool, call.arguments)
        try:
            access = tool.describe_access(call.arguments)
            write_paths = [
                str((cwd / target.value) if not Path(target.value).is_absolute() else Path(target.value))
                for target in access.targets
                if target.operation == "file_write" and target.value
            ]
            project_root = str(
                getattr(self.session, "project_root", None)
                or getattr(self.session, "workspace_dir", None)
                or self.workspace_dir
            )
            verdict = guard.inspect_call(
                tool_name=call.name,
                operations=sorted(access.operations),
                arguments=dict(call.arguments),
                write_paths=write_paths,
                project_root=project_root,
                session=self.session,
                cwd=str(cwd),
            )
        except Exception as exc:
            logger.warning("egress check raised for %s: %s", call.name, type(exc).__name__)
            verdict = EgressVerdict("ask", (EgressHit("personal", "check_failed", type(exc).__name__),))
        if verdict.allowed:
            return None
        self._emit_lifecycle("permission_decision", {
            "tool_name": call.name,
            "tool_call_id": call.id,
            "decision": "egress_" + verdict.action,
            "reason": verdict.reason,
            "risk_flags": ["memory_egress"],
            "source": "memory_egress",
        })
        if verdict.action == "reject":
            return ToolResult.fail(
                "Egress check refused this call: it contains a credential. Credentials never leave the "
                "machine, even with approval. Use an environment variable or ask the user to do it.\n"
                + describe_verdict(verdict),
                data=_egress_data(verdict),
            )
        return verdict

    def _prepare_invocation(
        self,
        original_call: ToolCall,
        effective_call: ToolCall,
        tool: Tool,
        workflow: AuthorizationWorkflow | None = None,
        egress: EgressVerdict | None = None,
    ) -> PreparedInvocation | ToolResult:
        """Resolve, approve and commit one call before any worker is started."""
        local_cancel = threading.Event()
        try:
            scope = self._access_scope()
        except Exception as exc:
            return ToolResult.fail(f"Permission store could not be read: {exc}")
        backend = self._execution_backend
        if backend is None:
            return ToolResult.fail("No execution backend is configured")
        runtime = self._runtime_for_preparation(tool, effective_call, local_cancel, scope)
        try:
            runtime.raise_if_cancelled()
        except ToolCancelledError as exc:
            return ToolResult.fail(str(exc))

        permission_started = time.perf_counter()
        try:
            fixed_cwd = self._chosen_cwd(tool, effective_call.arguments, scope) or backend.cwd()
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        identity = InvocationIdentity(
            self.capabilities.scope.session_id,
            self.capabilities.scope.run_id,
            effective_call.id,
            self.capabilities.scope.agent_task_id,
        )
        subject = PermissionSubject(tool.name, tool.requires_user_interaction, tool.describe_access,
            lambda arguments: validate_tool_arguments(tool, arguments), tool.approval_details,
            proposed_change=None if tool.proposed_change is None else (
                lambda arguments, path: tool.proposed_change(arguments, path, backend.metadata(path), runtime)))
        try:
            if tool.publication_request is not None:
                publication = self.permissions.plan_publication(
                    tool.publication_request(dict(effective_call.arguments)), cwd=Path(fixed_cwd.value), scope=scope)
                subject = publication_subject(tool, effective_call.arguments, publication)
        except PublicationError as exc:
            return ToolResult.fail(str(exc))
        except Exception as exc:
            logger.exception("could not prepare %s", tool.name)
            return ToolResult.fail(f"Could not read the repository: {type(exc).__name__}")
        commands = self.capabilities.commands
        subject = replace(subject, hook_answer=self._hook_answers.pop(effective_call.id, ("", "")),
                          user_links=self.session.authorization.user_links if self.session is not None else tuple,
                          private_memory=None if egress is None else _private_memory(egress),
                          commands_reach_local_servers=self.permissions.sandbox_local_servers,
                          commands_reach_registries=self.permissions.commands_reach_registries,
                          works_beside=self.works_beside,
                          **({} if commands is None else {"served_ports": commands.served_ports}))
        try:
            invocation = self.permissions.authorize(self.session, effective_call, subject, backend=backend,
                workflow=workflow or self.permission_workflow, cwd=fixed_cwd, scope=scope, identity=identity,
                requires_execution="execution" in tool.required_capabilities,
                requires_network="network" in tool.required_capabilities, cancelled=runtime.is_cancelled)
            permission = invocation.resolution
        except CallWouldFail as exc:
            return exc.result
        except Exception as exc:
            return ToolResult.fail(f"Could not authorize invocation: {exc}", data={"display_code": "permission.auth_save_failed", "display_params": {"error": str(exc)}})
        approval_wait_ms = (time.perf_counter() - permission_started) * 1_000
        self._emit_lifecycle("permission_decision", {
            "tool_name": effective_call.name,
            "tool_call_id": effective_call.id,
            "decision": permission.decision,
            "reason": permission.reason,
            "risk_flags": list(permission.risk_flags),
            "source": permission.source,
            **({"review": dict(permission.review)} if permission.review is not None else {}),
            "approval_wait_ms": round(approval_wait_ms, 3),
        })
        audit = {
            "decision": permission.decision,
            "source": permission.source,
            "reason_code": permission.reason_code,
            "decided_at": time.time(),
        }
        if permission.grant is not None:
            operations = permission.grant.operations
            audit["read_only"] = bool(operations) and set(operations) <= {"file_read", "network_read", "internal_read"}
        if permission.prompt is not None:
            audit["request_id"] = permission.prompt.request_id
            if permission.prompt.project_rule is not None:
                audit["project_rule"] = dict(permission.prompt.project_rule)
        if permission.review is not None:
            audit["review"] = dict(permission.review)
        changes = permission.changes
        if permission.source == "approval" and (
            changes.session_rules or changes.project_rules or changes.persistent_rules
        ):
            # The person's answer also saved a rule; the interface says so on the call.
            audit["remembered"] = True
            audit["session_only"] = not (changes.project_rules or changes.persistent_rules)
        if permission.decision != "allow" and permission.prompt is not None and runtime.is_cancelled():
            # The question was withdrawn because this agent was stopped; nobody refused it.
            stopped = ToolResult.fail(f"{effective_call.name} cancelled before it was approved")
            stopped.permission_audit = audit
            return stopped
        if permission.source == "unusable_call":
            # Nobody refused it: it names something that cannot be opened.
            return ToolResult.fail(permission.reason)
        if permission.decision != "allow":
            err = f"Permission denied: {permission.reason}"
            if permission.reason_code in {"permission.ask_denied", "permission.plan_denied"}:
                err = mode_blocked_message(tool.name, self.session)
            data = {
                "permission": {
                    "decision": permission.decision,
                    "reason": permission.reason,
                    "reason_code": permission.reason_code,
                    "reason_params": dict(permission.reason_params),
                    "risk_flags": list(permission.risk_flags),
                    "source": permission.source,
                },
                "reason_code": permission.reason_code,
                "display_code": permission.reason_code,
                "display_params": dict(permission.reason_params),
            }
            if egress is not None and permission.source in _ASKED:
                nobody = permission.source == "no_interaction"
                err = (
                    "Egress check held this call: it may carry private memory to a place others can see.\n"
                    + describe_verdict(egress)
                    + "\nRemove that content and try again, or ask the user whether it may be included.\n"
                    + ("No one is available to approve it, so it was skipped." if nobody else permission.reason)
                )
                data |= _egress_data(egress)
            denied = ToolResult.fail(err=err, data=data)
            denied.permission_audit = audit
            return denied
        if permission.grant is None:
            return ToolResult.fail(
                "Permission resolver returned allow without an invocation grant"
            )
        authorized = invocation.execution
        validate_permission = invocation.validator
        runtime = replace(runtime, access_scope=invocation.scope, execution=authorized, network=invocation.network,
                          publication=invocation.publication)
        final_arguments = dict(permission.final_arguments)
        try:
            concurrency_safe = bool(tool.is_concurrency_safe(final_arguments))
        except Exception:
            concurrency_safe = False
        effective_timeout = (
            tool.execution_timeout
            if tool.execution_timeout is not None
            else self.tool_timeout
        )
        if effective_timeout <= 0:
            effective_timeout = self.tool_timeout
        return PreparedInvocation(
            original_call=original_call,
            call=effective_call,
            tool=tool,
            final_arguments=final_arguments,
            resolution=permission,
            cwd=permission.grant.cwd,
            access_scope=invocation.scope,
            concurrency_safe=concurrency_safe,
            approval_wait_ms=approval_wait_ms,
            effective_timeout=effective_timeout,
            local_cancel=local_cancel,
            runtime=runtime,
            execution=authorized,
            before_execute=validate_permission,
            permission_audit=audit,
        )

    def _earlier_file_calls(self, path: ExecutionPath) -> list[ToolExecutionRecord]:
        name, cwd, found = Path(path.value).name, self._execution_backend.cwd(), []
        for record in list(getattr(self.session, "tool_executions", {}).values()):
            file = record.call.arguments.get("file")
            if record.result is None or not record.result.ok or not isinstance(file, str) or Path(file).name != name:
                continue
            try:
                if self._execution_backend.resolve_path(file, cwd=cwd).value == path.value:
                    found.append(record)
            except (OSError, ValueError):
                continue
        return found

    def _chosen_cwd(self, tool: Tool, arguments: dict, scope: AccessScope | None) -> ExecutionPath | None:
        """The folder a call names to run in, from the project folder on; None when it names none."""
        backend, requested = self._execution_backend, arguments.get(tool.cwd_argument) if tool.cwd_argument else None
        if backend is None or not requested:
            return None
        root = backend.resolve_path(str(self.session.workspace_dir if self.session is not None else self.workspace_dir))
        for base in (root, backend.cwd()):
            path = backend.resolve_path(str(requested), cwd=base)
            if scope is not None and scope.classify(path.value).value in {"outside", "forbidden"}:
                raise ValueError(
                    f"{tool.cwd_argument} {requested} is outside the folders of this session. "
                    "Leave it out and use full paths in the command."
                )
            if backend.metadata(path).kind == "directory":
                return path
        raise ValueError(f"{tool.cwd_argument} {requested} is not a folder in {root.value}; nothing was run")

    def _cwd_of(self, tool: Tool, arguments: dict) -> Path:
        try:
            chosen = self._chosen_cwd(tool, arguments, None)
        except (OSError, ValueError):
            chosen = None  # refused before it runs
        return Path(chosen.value) if chosen is not None else self._current_cwd()

    def _current_cwd(self) -> Path:
        try:
            return self.cwd_provider().resolve()
        except Exception:
            logger.debug("cwd_provider failed; falling back to workspace_dir", exc_info=True)
            return self.workspace_dir

    def _is_concurrency_safe(self, tool_call: ToolCall) -> bool:
        """按本次参数判断能否并发；未知/判断异常一律按排他执行。"""
        tool = self.tool_registry.get(tool_call.name)
        if tool is None:
            return False
        try:
            return bool(tool.is_concurrency_safe(dict(tool_call.arguments)))
        except Exception:
            return False

    def _partition_original_calls(
        self,
        indexed_calls: list[tuple[int, ToolCall, ToolCall, ToolResult | None]],
    ) -> list[list[tuple[int, ToolCall, ToolCall, ToolResult | None]]]:
        """Partition only on pre-permission arguments.

        A preparation failure remains a barrier. This prevents a later call
        from being merged into an earlier original batch merely because the
        failed call was removed from the runnable list.
        """
        batches: list[list[tuple[int, ToolCall, ToolCall, ToolResult | None]]] = []
        previous_safe = False
        for item in indexed_calls:
            _, _, effective_call, error = item
            safe = error is None and self._is_concurrency_safe(effective_call)
            if safe and batches and previous_safe:
                batches[-1].append(item)
            else:
                batches.append([item])
            previous_safe = safe
        return batches

    def _batch_workflow(self, calls: list[ToolCall]) -> AuthorizationWorkflow | None:
        """Let one answer allow every subagent the model starts together."""
        spawns = tuple(
            (call, str(call.arguments.get("task") or "")) for call in calls
            if call.name == SPAWN_AGENT and call.name in self.tool_registry
        )
        return self.permission_workflow.for_batch(spawns) if len(spawns) > 1 else None

    @staticmethod
    def _partition_prepared_calls(
        invocations: list[tuple[int, PreparedInvocation]],
    ) -> list[list[tuple[int, PreparedInvocation]]]:
        """Partition a single original batch using final approved arguments."""
        batches: list[list[tuple[int, PreparedInvocation]]] = []
        previous_safe = False
        for item in invocations:
            safe = item[1].concurrency_safe
            if safe and batches and previous_safe:
                batches[-1].append(item)
            else:
                batches.append([item])
            previous_safe = safe
        return batches

    def execute(
        self,
        tool_calls: list[ToolCall],
        on_call: Callable[[ToolCall], None] | None = None,
        on_result: Callable[[ToolCall, ToolResult], None] | None = None,
        on_phase: Callable[[ToolCall, str], None] | None = None,
        max_workers: int = 8,
    ) -> list[ToolExecutionOutcome]:
        """保持调用顺序切批执行,返回顺序恒等于输入。

        连续 concurrency-safe 调用并发；每个不安全调用独占一个批次。
        因此 `[read, read, write, read]` 是 `[read+read] → [write] → [read]`，
        不会把后面的 read 提前到 write 前面。
        """
        slots: list[ToolExecutionOutcome | None] = [None] * len(tool_calls)

        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")

        prepared: list[tuple[int, ToolCall, ToolCall, ToolResult | None]] = []
        for idx, tool_call in enumerate(tool_calls):
            effective_call, error = self._prepare_tool_call(tool_call)
            prepared.append((idx, tool_call, effective_call, error))

        if on_call:
            for _, _, effective_call, _ in prepared:
                on_call(effective_call)

        def record_failure(idx: int, call: ToolCall, result: ToolResult) -> None:
            outcome = ToolExecutionOutcome(call=call, result=result, status="failed")
            slots[idx] = outcome
            self._emit_lifecycle(
                "tool_failure",
                {
                    "tool_name": call.name,
                    "tool_call_id": call.id,
                    "arguments": dict(call.arguments),
                    "status": "failed",
                    "duration_ms": 0,
                    "result": result.to_dict(),
                },
            )
            if on_result:
                on_result(call, result)

        def handle_outcome(outcome: ToolExecutionOutcome, metrics: dict[str, float]) -> None:
            self._emit_lifecycle(
                "post_tool_use" if outcome.result.ok else "tool_failure",
                {
                    "tool_name": outcome.call.name,
                    "tool_call_id": outcome.call.id,
                    "arguments": dict(outcome.call.arguments),
                    "status": outcome.status,
                    "total_duration_ms": metrics.get("total_duration_ms", 0.0),
                    "approval_wait_ms": metrics.get("approval_wait_ms", 0.0),
                    "execution_ms": metrics.get("execution_ms", 0.0),
                    "result": outcome.result.to_dict(),
                },
            )

        for batch in self._partition_original_calls(prepared):
            prepared_batch = self._prepare_batch(batch, max_workers)

            final_invocations: list[tuple[int, PreparedInvocation]] = []

            def run_final_segment() -> None:
                nonlocal final_invocations
                for final_batch in self._partition_prepared_calls(final_invocations):
                    for prepared_idx, outcome in self.executor.execute_batch(
                        final_batch,
                        max_workers=min(max_workers, len(final_batch)),
                        on_result=on_result,
                        on_phase=on_phase,
                        on_outcome=handle_outcome,
                    ).items():
                        slots[prepared_idx] = outcome
                final_invocations = []

            for idx, prepared_invocation, effective_call, error in prepared_batch:
                if error is not None:
                    run_final_segment()
                    record_failure(idx, effective_call, error)
                    continue
                assert prepared_invocation is not None
                final_invocations.append((idx, prepared_invocation))
            run_final_segment()

        return [slot for slot in slots if slot is not None]

    def _prepare_batch(
        self, batch: list[tuple[int, ToolCall, ToolCall, ToolResult | None]], max_workers: int,
    ) -> list[tuple[int, PreparedInvocation | None, ToolCall, ToolResult | None]]:
        """Decide every call of one concurrent batch; the result keeps their order.

        Questions to the user come one after another. In ``auto`` a model
        answers them, so calls that may run together are also reviewed together.
        """

        def prepare(item, workflow=None) -> tuple[int, PreparedInvocation | None, ToolCall, ToolResult | None]:
            idx, original_call, effective_call, error = item
            if error is not None:
                return idx, None, effective_call, error
            tool = self.tool_registry.get(effective_call.name)
            if tool is None:
                return idx, None, effective_call, ToolResult.fail(
                    f"Unknown tool: {effective_call.name}",
                    code="error.tool_unknown", params={"tool": effective_call.name},
                )
            egress = self._egress_check(effective_call, tool)
            if isinstance(egress, ToolResult):
                return idx, None, effective_call, egress
            prepared = self._prepare_invocation(original_call, effective_call, tool, workflow, egress)
            if isinstance(prepared, ToolResult):
                return idx, None, effective_call, prepared
            return idx, prepared, effective_call, None

        if len(batch) > 1 and self._reviewed_by_model():
            with ThreadPoolExecutor(min(max_workers, len(batch)), thread_name_prefix="wright-review") as pool:
                return [future.result() for future in [pool.submit(copy_context().run, prepare, item) for item in batch]]
        workflow = self._batch_workflow([call for _, _, call, error in batch if error is None])
        return [prepare(item, workflow) for item in batch]

    def _reviewed_by_model(self) -> bool:
        if not self._managed_permissions() or self.permission_workflow.reviewer is None:
            return False
        try:
            return self.permissions.reviews(self.session)
        except Exception:
            return False  # each call meets the same error on its own and fails


__all__ = ["PreparedInvocation", "ToolDispatchService", "ToolExecutionOutcome"]
