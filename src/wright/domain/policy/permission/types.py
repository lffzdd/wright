"""Value types shared by tool declarations and permission resolution."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from ...gateway.execution import ExecutionPath
from ...model.publication import Publication
from ...model.tool import (  # noqa: F401
    AccessTarget,
    PermissionOperation,
    ToolAccess,
    ToolResult,
)
from .settings import PermissionRule

PermissionDecision = Literal["allow", "deny", "ask"]


class CallWouldFail(Exception):
    """The call cannot succeed as it is, so nobody is asked to allow it."""

    def __init__(self, result: ToolResult) -> None:
        super().__init__(result.err)
        self.result = result


@dataclass(frozen=True)
class PermissionSubject:
    """The narrow tool contract required by permission resolution."""

    name: str
    requires_user_interaction: bool
    describe_access: Callable[[dict], ToolAccess]
    validate: Callable[[dict], ToolResult | None]
    approval_details: Callable[[dict, str], dict] | None = None
    publication: Publication | None = None
    # A hook that judged this call: "allow" or "ask", and why.
    hook_answer: tuple[str, str] = ("", "")
    user_links: Callable[[], tuple[str, ...]] = tuple
    # Ports of this computer that the session's running commands serve.
    served_ports: Callable[[], frozenset[int]] = frozenset
    # Whether a sandboxed command can connect to every server on this computer.
    commands_reach_local_servers: Callable[[], bool] = lambda: False
    # Whether a sandboxed command can connect to package registries without a question.
    commands_reach_registries: Callable[[], bool] = lambda: False
    # Whether the main task works in the directory while this side conversation wants to act.
    works_beside: Callable[[], bool] = lambda: False
    # The diff of a file edit, from its arguments and the resolved path, or why it would fail.
    proposed_change: Callable[[dict, ExecutionPath], dict | ToolResult] | None = None
    # What the call would send out of long-term memory: ``code`` and ``params``.
    # Only a person may allow that, whatever else allows the call.
    private_memory: Mapping[str, object] | None = None


@dataclass(frozen=True)
class InvocationIdentity:
    session_id: str
    run_id: str = ""
    call_id: str = ""
    agent_task_id: str | None = None


@dataclass(frozen=True)
class GrantTarget:
    path: ExecutionPath
    operation: PermissionOperation
    recursive: bool = False


@dataclass(frozen=True)
class NetworkTarget:
    url: str
    method: str
    operation: PermissionOperation
    # The destination may be local or private: the URL names such a host
    # literally (so its approval was explicit) or a host rule allows it.
    allow_private: bool = False


@dataclass(frozen=True)
class InvocationGrant:
    """Minimal immutable authority for exactly one tool invocation."""

    identity: InvocationIdentity
    environment_id: str
    cwd: ExecutionPath
    operations: frozenset[PermissionOperation]
    targets: tuple[GrantTarget, ...] = ()
    subject: str = ""
    command: str | None = None
    blocked_paths: tuple[ExecutionPath, ...] = ()
    shell_readable: tuple[ExecutionPath, ...] = ()
    shell_writable: tuple[ExecutionPath, ...] = ()
    network_enabled: bool = False
    policy_version: str = ""
    shell_readonly: tuple[ExecutionPath, ...] = ()
    network_targets: tuple[NetworkTarget, ...] = ()
    command_argv: tuple[str, ...] = ()
    executable_target: str = ""
    execution_mode: str = "sandbox"
    # Deny rules that also bind resources this invocation reaches on its own.
    denied_rules: tuple[PermissionRule, ...] = ()
    origin: str = ""
    # The project the origin belongs to; another folder for a session in its own worktree.
    project: str = ""
    # The one push or pull request this grant allows, exactly as approved.
    publication: Publication | None = None
    # The session's temporary folder, which commands get as TMPDIR.
    temporary: str = ""
    # Files authorized by name; see ``AccessScope.files``.
    shell_files: tuple[ExecutionPath, ...] = ()
    # File tools may read outside ``shell_readable`` whatever a sandboxed command can read there.
    open_read: bool = False
    # Ports of this computer the command may listen on.
    listen_ports: tuple[int, ...] = ()
    # Ports that commands of this session already serve on; this one may connect to them.
    reachable_ports: tuple[int, ...] = ()


@dataclass(frozen=True)
class AuthorizationChange:
    """A directory/config update committed only after final allow."""

    session_rules: tuple[PermissionRule, ...] = ()
    persistent_rules: tuple[PermissionRule, ...] = ()
    project_rules: tuple[PermissionRule, ...] = ()

    def __post_init__(self) -> None:
        for name in ("session_rules", "persistent_rules", "project_rules"):
            rules = tuple(getattr(self, name))
            if any(not isinstance(rule, PermissionRule) for rule in rules):
                raise TypeError("Authorization changes require typed permission rules")
            lifetime = {"session_rules": "session", "project_rules": "project", "persistent_rules": "user"}[name]
            for rule in rules:
                rule.validate_value()
                if rule.lifetime != lifetime:
                    raise ValueError("Authorization rule lifetime disagrees with its change")
            object.__setattr__(self, name, rules)


@dataclass(frozen=True)
class PermissionChoice:
    id: str
    label: str
    scope: str
    persistence: str
    lifetime: str = "once"
    resource_kind: str = "invocation"
    operations: tuple[str, ...] = ()
    resource: Mapping[str, object] = field(default_factory=dict)
    # The folder is the project itself, so interfaces can say that instead of a path.
    whole_project: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            **({"whole_project": True} if self.whole_project else {}),
            "id": self.id,
            "label": self.label,
            "scope": self.scope,
            "persistence": self.persistence,
            "lifetime": self.lifetime,
            "resource_kind": self.resource_kind,
            "operations": list(self.operations),
            "resource": dict(self.resource),
        }


@dataclass(frozen=True)
class PermissionPrompt:
    """Structured approval request shared by CLI, TUI and Web renderers."""

    request_id: str
    tool_name: str
    subject: str
    reason: str
    risk_flags: tuple[str, ...]
    targets: tuple[str, ...]
    choices: tuple[PermissionChoice, ...]
    principal: str = ""
    operation: str = ""
    grant_summary: str = ""
    preview: str = ""
    cwd: str = ""
    # The folder is the project's own, which the person knows without being told.
    in_project_root: bool = False
    command: str = ""
    # What the agent says the command does: its claim, shown as such and never judged by.
    command_note: str = ""
    http_method: str = ""
    http_target: str = ""
    shell_note: str = ""
    execution_mode: str = "sandbox"
    reason_code: str = ""
    reason_params: tuple[tuple[str, str], ...] = ()
    summary_code: str = ""
    summary_params: tuple[tuple[str, str], ...] = ()
    preview_truncated: bool = False
    risk_level: Literal["review", "elevated"] = "review"
    sandbox_readable: tuple[str, ...] = ()
    sandbox_writable: tuple[str, ...] = ()
    # Everything but credentials can be read, not only ``sandbox_readable``.
    sandbox_reads_openly: bool = False
    # A push or pull request in structured form; ``preview`` has the same as text.
    publication: Mapping[str, object] | None = None
    # What a file edit changes: ``diff``, ``additions``, ``deletions``, ``diff_truncated``.
    change: Mapping[str, object] | None = None
    # Where nobody can answer: the rule that would have allowed it, as ``--allow`` takes it.
    allow_rule: str = ""
    # There too: the narrowest rule a person can still save for the project so that the next run may. A stored record.
    project_rule: Mapping[str, object] | None = None
    # Private memory this call would send out: ``code`` and ``params``.
    private_memory: Mapping[str, object] | None = None

    def to_dict(self) -> dict[str, object]:
        payload = {
            "request_id": self.request_id,
            "tool_name": self.tool_name,
            "subject": self.subject,
            "reason": self.reason,
            "risk_flags": list(self.risk_flags),
            "targets": list(self.targets),
            "choices": [choice.to_dict() for choice in self.choices],
            "principal": self.principal,
            "operation": self.operation,
            "grant_summary": self.grant_summary,
            "preview": self.preview,
            "cwd": self.cwd,
            "command": self.command,
            "http_method": self.http_method,
            "http_target": self.http_target,
            "shell_note": self.shell_note,
            "execution_mode": self.execution_mode,
            "preview_truncated": self.preview_truncated,
            "risk_level": self.risk_level,
            "sandbox_readable": list(self.sandbox_readable),
            "sandbox_writable": list(self.sandbox_writable),
            "sandbox_reads_openly": self.sandbox_reads_openly,
        }
        if self.in_project_root:
            payload["in_project_root"] = True
        if self.command_note:
            payload["command_note"] = self.command_note
        if self.publication is not None:
            payload["publication"] = dict(self.publication)
        if self.change is not None:
            payload["change"] = dict(self.change)
        if self.private_memory is not None:
            payload["private_memory"] = dict(self.private_memory)
        if self.allow_rule:
            payload["allow_rule"] = self.allow_rule
        if self.reason_code:
            payload["reason_code"] = self.reason_code
            payload["reason_params"] = dict(self.reason_params)
        if self.summary_code:
            payload["summary_code"] = self.summary_code
            payload["summary_params"] = dict(self.summary_params)
        return payload


@dataclass(frozen=True)
class PermissionResponse:
    """Renderer/approval adapter response. Choice IDs are validated by Resolver."""

    choice: str
    updated_arguments: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        if self.updated_arguments is not None and not isinstance(
            self.updated_arguments, MappingProxyType
        ):
            object.__setattr__(
                self,
                "updated_arguments",
                MappingProxyType(dict(self.updated_arguments)),
            )


@dataclass(frozen=True)
class PermissionResolution:
    final_arguments: Mapping[str, object]
    decision: PermissionDecision
    reason: str
    risk_flags: tuple[str, ...] = ()
    source: str = "policy"
    grant: InvocationGrant | None = None
    changes: AuthorizationChange = AuthorizationChange()
    prompt: PermissionPrompt | None = None
    reason_code: str = ""
    reason_params: tuple[tuple[str, str], ...] = ()
    # What the reviewer of ``auto`` said about this call, when it was asked.
    review: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "final_arguments", MappingProxyType(dict(self.final_arguments)))
