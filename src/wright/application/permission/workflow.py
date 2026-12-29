"""Application approval workflow; domain resolution never waits for a user."""
from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from ...core.logger import get_logger
from ...domain.gateway.execution import ExecutionPath, PathResolver
from ...domain.model.mcp import MCP_TOOL_PREFIX, mcp_server_of
from ...domain.model.tool import ToolAccess, ToolCall, ToolResult
from ...domain.policy.permission.approval import (
    PermissionApprovalHandler,
    PermissionRequest,
    ResolvedTarget,
    UserInteractionHandler,
    normalize_response,
)
from ...domain.policy.permission.credentials import SHELL_READS_OPENLY
from ...domain.policy.permission.resolver import (
    PermissionPolicy,
    PermissionResolver,
    PreparedPermission,
    _pairs,
    _permission_shape,
    rememberable_access,
    sandbox_network_granted,
)
from ...domain.policy.permission.rule_names import allowing_rule, rule_for_run
from ...domain.policy.permission.scope import (
    AccessScope,
    directory_grant_candidates,
    is_under,
    path_module,
)
from ...domain.policy.permission.settings import (
    PermissionConfiguration,
    PermissionRule,
    PermissionSettings,
    command_dialect,
    direct_command_argv,
    redact_http_target,
    relative_to_root,
)
from ...domain.policy.permission.types import (
    AuthorizationChange,
    CallWouldFail,
    InvocationIdentity,
    PermissionChoice,
    PermissionPrompt,
    PermissionResolution,
    PermissionResponse,
    PermissionSubject,
)
from .review import Review, Reviewer

logger = get_logger(__name__)
_PREVIEW_LIMIT = 800
_BATCH_CHOICE = "allow_once_batch"


# An answer that is missing is no refusal: models told of a denial give the question up.
_UNANSWERED = (
    "The question was not answered: the user skipped it, or their interface cannot show it. Nothing was refused. "
    "If you need the answer, put the question into your reply, with its options, and end the turn. "
    "Otherwise go on and say what you assumed"
)
_NOBODY_TO_ANSWER = (
    "Nobody can answer questions in this run. Decide the open point yourself and say in your answer what you decided"
)


class ApprovalBatch:
    """Calls of one model step that one answer may allow together, each once.

    The card lists every call the answer covers. Each call is still resolved on
    its own, so deny rules and mode limits hold; only the question is not
    repeated, and nothing is remembered.
    """

    def __init__(self, calls: tuple[tuple[ToolCall, str], ...]) -> None:
        ids = [call.id for call, _ in calls]
        # The answer is matched to calls by id, so ids have to tell them apart.
        self._calls = calls if all(ids) and len(set(ids)) == len(ids) else ()
        self._allowed: dict[str, dict] = {}

    def following(self, tool_call: ToolCall) -> tuple[tuple[ToolCall, str], ...]:
        """The calls after ``tool_call``, which nobody has been asked about yet."""
        position = next((i for i, (call, _) in enumerate(self._calls) if call.id == tool_call.id), None)
        return () if position is None else self._calls[position + 1:]

    def allow_following(self, tool_call: ToolCall) -> None:
        self._allowed.update((call.id, deepcopy(call.arguments)) for call, _ in self.following(tool_call))

    def allows(self, tool_call: ToolCall) -> bool:
        return tool_call.id in self._allowed and self._allowed[tool_call.id] == tool_call.arguments


class BoundReview(Protocol):
    """The reviewer as one session's call uses it; the session and its cancellation are bound."""

    def __call__(self, request: PermissionRequest, *, attended: bool) -> Review: ...


def is_attended(handler: Any) -> bool:
    """Whether a person answers this handler. One that refuses everything has nobody behind it."""
    return handler is not None and getattr(handler, "attended", True) is not False


class AuthorizationWorkflow:
    """Collect approval and re-evaluate rewritten calls using a pure resolver."""

    def __init__(
        self,
        policy: PermissionPolicy | None = None,
        approval_handler: PermissionApprovalHandler | None = None,
        interaction_handler: UserInteractionHandler | None = None,
        *,
        settings: PermissionSettings | None = None,
        execution_mode: str = "sandbox",
        leaves_sandbox: bool = False,
        batch: ApprovalBatch | None = None,
        reviewer: Reviewer | None = None,
        review: BoundReview | None = None,
        attended: bool | None = None,
    ):
        """``reviewer`` answers questions in ``auto``; ``PermissionService`` binds it to a call as ``review``."""
        self.policy = policy or PermissionPolicy(settings)
        if settings is not None and self.policy.settings is None:
            self.policy = PermissionPolicy(settings)
        self.approval_handler = approval_handler
        self.interaction_handler = interaction_handler
        self.batch = batch
        self.reviewer = reviewer
        self.review = review
        self.attended = is_attended(approval_handler) if attended is None else attended

        self.resolver = PermissionResolver(self.policy, execution_mode=execution_mode, leaves_sandbox=leaves_sandbox)

    def for_agent(
        self, *, notify_phase: Any, origin: dict[str, Any], cancelled: Any = None,
    ) -> AuthorizationWorkflow:
        """This workflow as a child agent uses it.

        Policy, resolver and decisions are shared unchanged; only the approval
        adapter reports phases on the child's stream and names the child.
        """
        scoped = getattr(self.approval_handler, "scoped", None)
        if not callable(scoped):
            return self
        child = copy(self)
        child.approval_handler = scoped(notify_phase=notify_phase, origin=origin, cancelled=cancelled)
        return child

    def for_batch(self, calls: tuple[tuple[ToolCall, str], ...]) -> AuthorizationWorkflow:
        """This workflow for calls that one answer may allow together."""
        grouped = copy(self)
        grouped.batch = ApprovalBatch(calls)
        return grouped

    @staticmethod
    def _denied_text(choice: str, reason: str, tool_name: str, command: str, attended: bool = True, allow_rule: str = "") -> str:
        """What the model reads: why it was asked, and that the refusal covers the call as a whole."""
        # The reason may quote a long command, which the model has just written itself.
        shown = reason if len(reason) <= 200 else reason[:200] + "…"
        text = f"Approval denied: {choice or 'empty choice'}. Asked because: {shown}"
        if tool_name == "shell" and direct_command_argv(command) is None:
            text += (
                ". None of this command ran. The refusal is for the command as a whole; "
                "parts that need no approval can run in a call of their own"
            )
        if not attended:
            # Models otherwise try again, or answer as if the call had worked.
            text += (
                ". The call did not run and has no result. Nobody can approve anything in this run, so the same call "
                "will be refused again: go on without it, and say in your answer what you could not do"
            )
            if allow_rule:
                text += f". The user can allow it by adding --allow '{allow_rule}' to the command that starts the run; tell them so"
        return text

    def resolve(
        self,
        tool_call: ToolCall,
        subject: PermissionSubject,
        *,
        backend: PathResolver | None,
        scope: AccessScope,
        identity: InvocationIdentity,
        cwd: ExecutionPath | None = None,
        session_rules: tuple[PermissionRule, ...] = (),
        interaction_mode: str = "agent",
        permission_mode: str | None = None,
        _rewrite_depth: int = 0,
    ) -> PermissionResolution:
        prepared = self.resolver.prepare(tool_call, subject, backend=backend, scope=scope, identity=identity, cwd=cwd, session_rules=session_rules, interaction_mode=interaction_mode, permission_mode=permission_mode)
        if isinstance(prepared, PermissionResolution):
            return prepared
        arguments = prepared.arguments
        access = subject.describe_access(arguments)
        effective_access = prepared.access
        resolved = prepared.targets
        fixed_cwd = prepared.cwd
        remember_rule = prepared.remember_rule
        access_subject = effective_access.subject
        decision, reason, source = prepared.decision, prepared.reason, prepared.source
        reason_code, reason_params = prepared.reason_code, dict(prepared.reason_params)
        prompt = self._prompt(
            tool_call,
            subject.name,
            effective_access,
            resolved,
            identity,
            reason,
            remember_rule=remember_rule,
            subject=access_subject,
            cwd=fixed_cwd,
            scope=scope,
            reason_code=reason_code,
            reason_params=reason_params,
            details=subject.approval_details(arguments, fixed_cwd.value) if subject.approval_details else {},
            change=_proposed_change(subject, arguments, resolved) if decision == "ask" else None,
            executable=prepared.executable,
            executable_target=prepared.executable_target,
            missing_command_rules=prepared.missing_command_rules,
        )
        private_memory = getattr(subject, "private_memory", None)
        if private_memory is not None:
            prompt = replace(prompt, private_memory=private_memory, risk_level="elevated",
                             risk_flags=(*prompt.risk_flags, "memory_egress"))
        request = PermissionRequest(
            tool_call,
            arguments,
            effective_access,
            resolved,
            fixed_cwd,
            scope,
            identity,
            prompt,
        )

        if decision == "deny":
            return PermissionResolution(
                arguments, "deny", reason, effective_access.risk_flags, source,
                prompt=prompt, reason_code=reason_code, reason_params=_pairs(reason_params),
            )
        def ask(question: PermissionRequest) -> PermissionResolution:
            return self._ask(question, subject, access, prepared, session_rules, backend, interaction_mode,
                             permission_mode, _rewrite_depth)

        if decision == "allow":
            if private_memory is not None:
                answer = ask(request.with_prompt(_only_about_memory(prompt)))
                if answer.decision != "allow" or answer.final_arguments != arguments:
                    return answer
                source = "approval"
            return self._allowed(
                arguments,
                effective_access,
                resolved,
                fixed_cwd,
                identity,
                reason,
                source,
                backend=backend,
                scope=scope,
                remember_rule=remember_rule,
                session_rules=session_rules,
                tool_name=subject.name,
                command_argv=self._command_argv(access_subject, prepared.executable) if prepared.command_rule else (),
                executable_target=prepared.executable_target if prepared.command_rule else "",
                reason_code=reason_code,
                reason_params=reason_params,
            )

        if not prepared.reviewable or self.review is None:
            return ask(request)
        review = self.review(request, attended=self.attended)
        if review.decision == "allow" and private_memory is not None:
            # The reviewer answers for the call, not for what it would reveal.
            resolution = ask(request.with_prompt(_only_about_memory(prompt)))
        elif review.decision == "allow":
            network = "shell" in effective_access.operations and effective_access.operations & {"network_read", "network_write"}
            resolution = self._allowed(
                arguments, effective_access, resolved, fixed_cwd, identity, review.text, "auto_review",
                backend=backend, scope=scope, session_rules=session_rules, tool_name=subject.name,
                choice="allow_once_network" if network else "allow_once",
                reason_code=review.code, reason_params=dict(review.params),
            )
        elif review.decision == "block":
            resolution = PermissionResolution(
                arguments, "deny", review.text, effective_access.risk_flags, "auto_review",
                prompt=prompt, reason_code=review.code, reason_params=review.params,
            )
        else:
            # The user decides after all, and reads why.
            resolution = ask(request.with_prompt(
                replace(prompt, reason=review.text, reason_code=review.code, reason_params=review.params),
            ))
            if resolution.decision == "allow" and self.reviewer is not None:
                self.reviewer.user_allowed()
        return replace(resolution, review=review.audit())

    def _allowing_rule(
        self, request: PermissionRequest, subject: PermissionSubject, session_rules: tuple[PermissionRule, ...],
        backend: PathResolver | None, interaction_mode: str, permission_mode: str | None,
    ) -> str:
        """The ``--allow`` rule that would have let this call run; empty when no short one would."""
        text = allowing_rule(
            subject.name, request.access.subject, dialect=command_dialect(request.cwd.value), leaves_sandbox=self.resolver.leaves_sandbox,
        )
        if not text:
            return ""
        try:
            rule = replace(rule_for_run(text, "allow"), lifetime="run")
        except (TypeError, ValueError):
            return ""
        allowed = self._would_allow(rule, request, subject, session_rules, backend, interaction_mode, permission_mode)
        return text if allowed else ""

    def _project_rule(
        self, request: PermissionRequest, subject: PermissionSubject, prepared: PreparedPermission, session_rules: tuple[PermissionRule, ...],
        backend: PathResolver | None, interaction_mode: str, permission_mode: str | None,
    ) -> dict | None:
        """The narrowest rule for the project that would have let this call run; None when none would."""
        offered = {choice.id: choice.resource for choice in request.prompt.choices if choice.lifetime == "project"}
        candidates = []
        if "shell" in request.access.operations:
            program = offered.get("allow_project_command_executable")
            argv = direct_command_argv(request.access.subject, dialect=command_dialect(request.cwd.value)) or ()
            if program and len(argv) > 1:
                candidates.append({**program, "argv": [prepared.executable, *argv[1:]], "command_match": "argv_prefix"})
            elif program:
                candidates.append(program)
        else:
            candidates += [offered.get(f"allow_project_{kind}") for kind in ("rule", "publication", "website")]
        for record in filter(None, candidates):
            try:
                rule = PermissionRule.from_persistent(dict(record))
                rule.validate_grant()
            except (TypeError, ValueError):
                continue
            if self._would_allow(rule, request, subject, session_rules, backend, interaction_mode, permission_mode):
                return rule.to_persistent()
        return None

    def _would_allow(
        self, rule: PermissionRule, request: PermissionRequest, subject: PermissionSubject, session_rules: tuple[PermissionRule, ...],
        backend: PathResolver | None, interaction_mode: str, permission_mode: str | None,
    ) -> bool:
        # Tried out, because a rule of the user's own may still ask, and some calls no rule allows.
        settings = self.policy.settings or PermissionSettings()
        if not isinstance(settings, PermissionConfiguration):
            settings = PermissionConfiguration.from_settings(settings)
        settings = replace(settings, allow=(*settings.allow, rule))
        if rule.lifetime == "run":
            settings = replace(settings, run_allow=(*settings.run_allow, rule))
        allowing = PermissionResolver(
            PermissionPolicy(settings), execution_mode=self.resolver.execution_mode, leaves_sandbox=self.resolver.leaves_sandbox,
        )
        found = allowing.prepare(
            request.tool_call, subject, backend=backend, scope=request.scope, identity=request.identity, cwd=request.cwd,
            session_rules=session_rules, interaction_mode=interaction_mode, permission_mode=permission_mode,
        )
        return found.decision == "allow"

    def _ask(
        self,
        request: PermissionRequest,
        subject: PermissionSubject,
        access: ToolAccess,
        prepared: PreparedPermission,
        session_rules: tuple[PermissionRule, ...],
        backend: PathResolver | None,
        interaction_mode: str,
        permission_mode: str | None,
        _rewrite_depth: int,
    ) -> PermissionResolution:
        """Put the question to the user and act on the answer."""
        if self.approval_handler is not None and not self.attended and not subject.requires_user_interaction and request.prompt.private_memory is None:
            rule = self._allowing_rule(request, subject, session_rules, backend, interaction_mode, permission_mode)
            request = request.with_prompt(replace(request.prompt, allow_rule=rule))
        tool_call, arguments, prompt = request.tool_call, request.arguments, request.prompt
        effective_access, resolved, fixed_cwd = request.access, request.targets, request.cwd
        scope, identity, reason = request.scope, request.identity, prompt.reason
        remember_rule, access_subject = prepared.remember_rule, effective_access.subject
        handler = (
            self.interaction_handler
            if subject.requires_user_interaction
            else self.approval_handler
        )
        if handler is None:
            if not subject.requires_user_interaction and prompt.private_memory is None:
                prompt = replace(prompt, project_rule=self._project_rule(
                    request, subject, prepared, session_rules, backend, interaction_mode, permission_mode,
                ))
            return PermissionResolution(
                arguments,
                "deny",
                f"{reason}; no interaction adapter is available",
                effective_access.risk_flags,
                "no_interaction",
                prompt=prompt,
                reason_code="permission.no_adapter",
                reason_params=_pairs({"reason": reason}),
            )
        try:
            if self.batch is not None and self.batch.allows(tool_call) and prompt.private_memory is None:
                response = PermissionResponse("allow_once")
            else:
                response = normalize_response(handler(request))
        except Exception as exc:
            return PermissionResolution(
                arguments,
                "deny",
                f"The permission adapter failed: {type(exc).__name__}: {exc}",
                effective_access.risk_flags,
                "approval_error",
                prompt=prompt,
                reason_code="permission.adapter_failed",
                reason_params=_pairs({"error_type": type(exc).__name__, "error": str(exc)}),
            )
        if subject.requires_user_interaction and response.choice == "deny":
            return PermissionResolution(
                arguments,
                "deny",
                _UNANSWERED if self.attended else _NOBODY_TO_ANSWER,
                effective_access.risk_flags,
                "approval",
                prompt=prompt,
                reason_code="permission.question_unanswered",
            )
        if response.choice in {"ask", "abstain", "deny", ""}:
            return PermissionResolution(
                arguments,
                "deny",
                self._denied_text(response.choice, reason, subject.name, access_subject, self.attended, prompt.allow_rule),
                effective_access.risk_flags,
                "approval",
                prompt=prompt,
                reason_code="permission.approval_denied",
                reason_params=_pairs({"choice": response.choice or "empty choice"}),
            )
        if response.choice not in {choice.id for choice in prompt.choices}:
            return PermissionResolution(
                arguments,
                "deny",
                f"Approval returned a choice this request did not offer: {response.choice}",
                effective_access.risk_flags,
                "invalid_choice",
                prompt=prompt,
                reason_code="permission.invalid_choice",
                reason_params=_pairs({"choice": response.choice}),
            )

        final_arguments = dict(response.updated_arguments or arguments)
        if response.updated_arguments is not None:
            try:
                updated_access = subject.describe_access(final_arguments)
            except Exception as exc:
                return self._deny(
                    final_arguments,
                    f"The rewritten access description failed: {exc}",
                    reason_code="permission.updated_access_failed",
                    reason_params={"error": str(exc)},
                    source="updated_access_description_error",
                )
            validation_error = subject.validate(final_arguments)
            if validation_error is not None:
                return self._deny(
                    final_arguments,
                    f"The rewritten arguments are invalid: {validation_error.err}",
                    reason_code="permission.updated_arguments_invalid",
                    reason_params={"error": validation_error.err},
                    source="updated_arguments_invalid",
                )
            if _permission_shape(updated_access) != _permission_shape(access):
                # The old decision cannot authorize a changed path, command,
                # URL, operation, or subject.  One explicit re-evaluation is
                # allowed; a second rewrite is rejected by the executor.
                updated_call = type(tool_call)(tool_call.name, final_arguments, tool_call.id)
                if _rewrite_depth >= 1:
                    return self._deny(
                        final_arguments,
                        "The approver rewrote permission-related arguments a second time, so this call was denied",
                        reason_code="permission.rewrite_loop",
                        source="rewrite_loop",
                    )
                return self._resolve_updated(
                    updated_call,
                    subject,
                    backend=backend,
                    scope=scope,
                    identity=identity,
                    cwd=fixed_cwd,
                    session_rules=session_rules,
                    interaction_mode=interaction_mode,
                    permission_mode=permission_mode,
                    _rewrite_depth=_rewrite_depth + 1,
                )

        choices_by_id = {choice.id: choice for choice in prompt.choices}
        selected = choices_by_id.get(response.choice)
        if selected is None:
            return PermissionResolution(
                arguments,
                "deny",
                f"Approval returned a choice this request did not offer: {response.choice}",
                effective_access.risk_flags,
                "invalid_choice",
                prompt=prompt,
                reason_code="permission.invalid_choice",
                reason_params=_pairs({"choice": response.choice}),
            )
        if response.choice == _BATCH_CHOICE and self.batch is not None:
            self.batch.allow_following(tool_call)
        command_set = response.choice.endswith("_command_set")
        selected_rule = PermissionRule.from_mapping(dict(selected.resource)) if selected.resource.get("kind") and not command_set else None
        resolution = self._allowed(
            final_arguments,
            effective_access,
            resolved,
            fixed_cwd,
            identity,
            f"{reason}; approved by {response.choice}",
            "approval",
            backend=backend,
            scope=scope,
            remember_rule=remember_rule,
            session_rules=session_rules,
            tool_name=subject.name,
            choice=response.choice,
            selected_rule=selected_rule,
            selected_rules=prepared.missing_command_rules if command_set else (),
            command_argv=self._command_argv(access_subject, prepared.executable) if selected_rule is not None and selected_rule.kind == "command" else (),
            executable_target=prepared.executable_target if selected_rule is not None and selected_rule.kind == "command" else "",
        )
        return resolution


    def _resolve_updated(self, *args, **kwargs) -> PermissionResolution:
        # A rewritten request is deliberately resolved from scratch.  The
        # executor tracks one rewrite round and rejects a second resource
        # change rather than allowing an approval loop.
        return self.resolve(*args, **kwargs)


    def _prompt(
        self,
        tool_call: ToolCall,
        tool_name: str,
        access: ToolAccess,
        targets: tuple[ResolvedTarget, ...],
        identity: InvocationIdentity,
        reason: str,
        *,
        remember_rule: PermissionRule | None,
        subject: str,
        cwd: ExecutionPath,
        scope: AccessScope,
        reason_code: str = "",
        reason_params: dict[str, str] | None = None,
        details: dict | None = None,
        change: dict | None = None,
        executable: str = "",
        executable_target: str = "",
        missing_command_rules: tuple[PermissionRule, ...] = (),
    ) -> PermissionPrompt:
        choices = [PermissionChoice("allow_once", "Allow once", "This invocation only", "Not saved")]
        if remember_rule is not None:
            operations = remember_rule.operations or tuple(sorted(access.operations))
            resource_scope = remember_rule.describe()
            if remember_rule.kind == "file":
                resource_scope = path_module(remember_rule.root).join(remember_rule.root, remember_rule.pattern)
            elif remember_rule.kind == "directory":
                resource_scope = remember_rule.resource_root(str(cwd.value))
            elif remember_rule.kind == "website":
                resource_scope = remember_rule.host
            elif remember_rule.kind == "network":
                resource_scope = f"{', '.join(remember_rule.methods)} {remember_rule.scheme}://{remember_rule.host}:{remember_rule.port}"
            elif remember_rule.kind == "shell":
                resource_scope = f"{remember_rule.pattern} · {remember_rule.cwd}"
            candidates = [(remember_rule.kind if remember_rule.kind in {"publication", "website"} else "rule", remember_rule, resource_scope)]
            if remember_rule.kind == "network":
                path = urlsplit(next((str(item.declaration.value) for item in targets if item.declaration.kind == "url"), "")).path or "/"
                path_rule = replace(remember_rule, path=path, path_match="exact")
                candidates.insert(0, ("network_path", path_rule, f"{', '.join(path_rule.methods)} {path_rule.display_target(cwd.value)}"))
            if remember_rule.kind == "shell" and executable:
                argv = direct_command_argv(subject, dialect=command_dialect(cwd.value))
                if argv:
                    command_rule = PermissionRule(tool_name, kind="command", argv=(executable,), command_match="executable", cwd=cwd.value, sandbox_key=remember_rule.sandbox_key, execution_mode=self.resolver.execution_mode, operations=("shell",), executable_target=executable_target)
                    candidates.append(("command_executable", command_rule, command_rule.describe()))
                    # A small explicit read-subcommand set gives useful prefixes;
                    # interpreter flags remain covered by the executable choice.
                    # On the host, repository config and hooks decide what these
                    # "read" subcommands run, so the prefix would not stay read-only.
                    if (self.resolver.execution_mode == "sandbox" and len(argv) > 1 and argv[0].split("/")[-1] == "git"
                            and argv[1] in {"status", "diff", "log", "show", "rev-parse", "ls-files"}):
                        prefix = replace(command_rule, argv=(executable, argv[1]), command_match="argv_prefix")
                        candidates.append(("command_prefix", prefix, prefix.describe()))
            if remember_rule.kind == "shell" and len(missing_command_rules) == 1:
                only = missing_command_rules[0]
                candidates.append(("command_executable", only, only.describe()))
            elif remember_rule.kind == "shell" and missing_command_rules:
                programs = [rule.argv[0] for rule in missing_command_rules]
                for lifetime, label in (("session", "This conversation (including resume)"), ("project", "This project"), ("user", "All projects")):
                    choices.append(PermissionChoice(f"allow_{lifetime}_command_set", label, ", ".join(programs), label, lifetime, "command", ("shell",),
                        {"kind": "command", "command_match": "executable", "argv": programs[:1], "programs": programs}))
            if remember_rule.kind == "tool" and mcp_server_of(remember_rule.tool_name):
                # The subject names the server, which may hold ``__`` itself.
                every = replace(remember_rule, tool_name=f"{MCP_TOOL_PREFIX}{subject.partition(':')[0]}__*")
                candidates.append(("mcp_server", every, every.describe()))
            for suffix, candidate, candidate_scope in candidates:
                for lifetime, label in (("session", "This conversation (including resume)"), ("project", "This project"), ("user", "All projects")):
                    # A destination already names one repository, whatever the project.
                    if (candidate.kind == "shell" and lifetime != "session") or (candidate.kind == "publication" and lifetime == "user"):
                        continue
                    record = replace(candidate, lifetime=lifetime)
                    choices.append(PermissionChoice(f"allow_{lifetime}_{suffix}", label, candidate_scope, label,
                                                    lifetime, record.kind, record.operations or operations, record.to_persistent()))
        choices.extend(_directory_choices(access, targets, scope))
        if "shell" in access.operations and self.resolver.execution_mode == "sandbox":
            network_ops = ("network_read", "network_write")
            network_scope = "Sandbox commands may use the network; file isolation remains"
            for lifetime, label in (("session", "This conversation (including resume)"), ("project", "This project"), ("user", "All projects")):
                record = replace(PermissionRule.sandbox_network_grant(), lifetime=lifetime)
                choices.append(PermissionChoice(
                    f"allow_{lifetime}_sandbox_network", label, network_scope, label,
                    lifetime, "sandbox_network", network_ops, record.to_persistent(),
                ))
            choices.append(PermissionChoice("allow_once_network", "Allow this command with network", "This command only; filesystem isolation remains", "Not saved"))
        following = self.batch.following(tool_call) if self.batch is not None else ()
        if following:
            tasks = [subject, *(text for _, text in following)]
            choices.append(PermissionChoice(
                _BATCH_CHOICE, f"Allow all {len(tasks)}", "\n".join(f"{i}. {task}" for i, task in enumerate(tasks, 1)),
                "Not saved", resource={"tasks": tasks},
            ))
        choices.append(PermissionChoice("deny", "Deny", "No execution", "Not saved"))
        choices = tuple(choices)
        target_display = tuple(dict.fromkeys(_target_text(item) for item in targets))
        grant_summary = f"This invocation only: {'; '.join(target_display)}"
        summary_code = "permission.scope.invocation_only"
        summary_params = {"targets": "; ".join(target_display)}
        preview, http_method, http_target, command, shell_note, preview_truncated = _display_details(
            details or {}, cwd.value
        )
        if command and self.resolver.execution_mode == "host":
            shell_note = f"Approves this whole command on the host at {cwd.value}. No OS filesystem or network isolation applies; scripts and subprocesses have the host account access."
        publication = (details or {}).get("publication")
        if publication is not None:
            # Nothing the user approves here may be cut off.
            preview, preview_truncated = str((details or {}).get("preview", "")), False
        shown_subject = http_target or subject
        sandboxed = bool(command) and self.resolver.execution_mode == "sandbox"
        sandbox_readable = tuple(str(root) for root in scope.roots) if sandboxed else ()
        sandbox_writable = tuple(str(root) for root in scope.writable_roots) if sandboxed else ()
        if sandboxed:
            shell_note += (
                f" It can read this computer's files except credentials, and write only to {', '.join(sandbox_writable)}. Approval does not widen that."
                if SHELL_READS_OPENLY else
                f" Readable directories: {', '.join(sandbox_readable)}, plus system runtime directories. Approval does not widen them."
            )
        return PermissionPrompt(
            request_id=tool_call.id or f"{identity.session_id}:{identity.call_id}",
            tool_name=tool_name,
            subject=shown_subject,
            reason=reason,
            risk_flags=access.risk_flags,
            targets=target_display,
            choices=choices,
            principal=identity.agent_task_id or identity.session_id,
            operation=", ".join(sorted(access.operations)),
            grant_summary=grant_summary,
            preview=preview,
            cwd=cwd.value,
            in_project_root=scope.is_project_folder(cwd.value),
            command=command,
            command_note=" ".join(str((details or {}).get("command_note", "")).split())[:200],
            http_method=http_method,
            http_target=http_target,
            shell_note=shell_note,
            execution_mode=self.resolver.execution_mode,
            sandbox_readable=sandbox_readable,
            sandbox_writable=sandbox_writable,
            sandbox_reads_openly=sandboxed and SHELL_READS_OPENLY,
            reason_code=reason_code,
            reason_params=_pairs(reason_params or {}),
            summary_code=summary_code,
            summary_params=_pairs(summary_params),
            preview_truncated=preview_truncated,
            publication=publication,
            change=change,
            risk_level="elevated" if set(access.risk_flags) & {
                "deletes_files", "recursive_delete", "moves_files", "modifies_git_state", "mutates_remote_state",
            } else "review",
        )


    def _allowed(
        self,
        arguments: dict,
        access: ToolAccess,
        targets: tuple[ResolvedTarget, ...],
        cwd: ExecutionPath,
        identity: InvocationIdentity,
        reason: str,
        source: str,
        *,
        backend: PathResolver | None,
        scope: AccessScope,
        remember_rule: PermissionRule | None = None,
        session_rules: tuple[PermissionRule, ...] = (),
        choice: str = "allow_once",
        reason_code: str = "",
        reason_params: dict[str, str] | None = None,
        selected_rule: PermissionRule | None = None,
        selected_rules: tuple[PermissionRule, ...] = (),
        command_argv: tuple[str, ...] = (),
        executable_target: str = "",
        tool_name: str = "",
    ) -> PermissionResolution:
        added_session: list[PermissionRule] = []
        persistent_rules: list[PermissionRule] = []
        project_rules: list[PermissionRule] = []
        persistable = selected_rule if selected_rule is not None else remember_rule
        if persistable is not None and choice.startswith("allow_") and choice not in {"allow_once", "allow_once_network", _BATCH_CHOICE}:
            lifetime = choice.split("_")[1]
            rule = replace(persistable, lifetime=lifetime)
            if lifetime in {"session", "project"} and rule.kind in {"file", "directory"} and is_under(rule.root, str(scope.origin)):
                pattern = relative_to_root(rule.root, str(scope.origin)) or ""
                if rule.kind == "file":
                    pattern = f"{pattern}/{rule.pattern}" if pattern else rule.pattern
                rule = replace(rule, root="", root_kind="workspace", pattern=pattern)
            records = [replace(item, lifetime=lifetime) for item in selected_rules] or [rule]
            if lifetime == "session":
                added_session.extend(records)
            elif lifetime == "project":
                project_rules.extend(records)
            elif lifetime == "user":
                persistent_rules.extend(records)
        network_enabled = _network_capability_enabled(
            choice, access, selected_rule, session_rules, self.policy.settings, self.resolver.execution_mode,
        )
        return self.resolver.issue(arguments, access, targets, cwd, identity, reason, source, backend=backend, scope=scope,
            changes=AuthorizationChange(tuple(added_session), tuple(persistent_rules), tuple(project_rules)), network_enabled=network_enabled, tool_name=tool_name, session_rules=(*session_rules, *added_session), command_argv=command_argv, executable_target=executable_target, reason_code=reason_code, reason_params=reason_params)

    @staticmethod
    def _command_argv(command: str, executable: str) -> tuple[str, ...]:
        argv = direct_command_argv(command)
        return (executable, *argv[1:]) if argv and executable else ()

    @staticmethod
    def _deny(
        arguments: dict,
        reason: str,
        *,
        risk_flags: tuple[str, ...] = (),
        source: str,
        reason_code: str = "",
        reason_params: dict[str, str] | None = None,
    ) -> PermissionResolution:
        return PermissionResolution(
            arguments, "deny", reason, risk_flags, source,
            reason_code=reason_code,
            reason_params=_pairs(reason_params or {}),
        )


_LIFETIMES = (("session", "This conversation (including resume)"), ("project", "This project"), ("user", "All projects"))
_FILE_OPERATIONS = frozenset({"file_read", "file_write"})


def _only_about_memory(prompt: PermissionPrompt) -> PermissionPrompt:
    """The question for a call that needs none but for the private memory in it."""
    return replace(
        prompt, reason="This operation needs approval", reason_code="permission.needs_approval", reason_params=(),
        choices=tuple(choice for choice in prompt.choices if choice.id in {"allow_once", "allow_once_network", "deny"}),
    )


def _directory_choices(access: ToolAccess, targets: tuple[ResolvedTarget, ...], scope: AccessScope) -> list[PermissionChoice]:
    """Recursive directory grants covering every target, nearest directory first.

    The nearest keeps the original ``allow_<lifetime>_directory_<access>`` id;
    each higher level adds ``_<level>``. The chosen record travels in the
    choice, so the grant is exactly the directory the user saw.
    """
    if not access.operations or not access.operations <= _FILE_OPERATIONS or not rememberable_access(access):
        return []
    located = [item for item in targets if item.path is not None]
    if not located or any(item.declaration.kind not in {"file", "directory"} for item in located):
        return []
    directories = tuple(dict.fromkeys(
        (item.path.parent if item.declaration.kind == "file" else item.path).value for item in located
    ))
    candidates = directory_grant_candidates(directories, scope, home=str(Path.home()))
    writes = "file_write" in access.operations
    same = path_module(directories[0]).normcase
    choices: list[PermissionChoice] = []
    for lifetime, label in _LIFETIMES:
        for level, directory in enumerate(candidates):
            suffix = f"_{level}" if level else ""
            for access_kind, ops in (("read", ("file_read",)), ("write", ("file_read", "file_write"))):
                if writes and access_kind == "read":
                    continue
                record = PermissionRule("*", kind="directory", root=directory, recursive=True, operations=ops, lifetime=lifetime)
                choices.append(PermissionChoice(f"allow_{lifetime}_directory_{access_kind}{suffix}", label,
                    directory, label, lifetime, "directory", ops, record.to_persistent(),
                    whole_project=same(directory) == same(str(scope.origin))))
    return choices


def _proposed_change(subject: PermissionSubject, arguments: dict, targets: tuple[ResolvedTarget, ...]) -> dict | None:
    path = next((item.path for item in targets if item.path is not None), None)
    if subject.proposed_change is None or path is None:
        return None
    try:
        change = subject.proposed_change(arguments, path)
    except Exception:
        # The question is still asked; the arguments remain on the call itself.
        logger.warning("could not show what %s would change", subject.name, exc_info=True)
        return None
    if isinstance(change, ToolResult):
        raise CallWouldFail(change)
    return change


def _display_details(details: dict, cwd: str) -> tuple[str, str, str, str, str, bool]:
    preview = str(details.get("preview", ""))
    command = str(details.get("command", ""))
    http_method = str(details.get("http_method", ""))
    url = details.get("http_target", "")
    http_target = redact_http_target(url) if url else ""
    count = details.get("header_count", 0)
    if count:
        http_target += f" (headers redacted: {count})"
    if details.get("has_body"):
        http_target += " (body redacted)"
    shell_note = (
        f"Approves this whole command in a local process at {cwd}. "
        "The process and its descendants remain inside the approved filesystem OS sandbox. "
        "Network is disabled unless separately approved for this command."
    ) if command else ""
    return _bound_preview(preview), http_method, http_target, command, shell_note, len(preview) > _PREVIEW_LIMIT


def _target_text(item: ResolvedTarget) -> str:
    if item.path is not None:
        return item.path.value
    if item.declaration.kind == "url":
        return redact_http_target(str(item.declaration.value))
    return str(item.declaration.value)


def _bound_preview(text: str) -> str:
    if len(text) <= _PREVIEW_LIMIT:
        return text
    return text[:_PREVIEW_LIMIT]


def _network_capability_enabled(
    choice: str,
    access: ToolAccess,
    selected_rule: PermissionRule | None,
    session_rules: tuple[PermissionRule, ...],
    settings,
    execution_mode: str,
) -> bool:
    if execution_mode != "sandbox":
        return False
    if choice == "allow_once_network" or (selected_rule is not None and selected_rule.kind == "sandbox_network"):
        return True
    requested = "shell" in access.operations and bool(access.operations & {"network_read", "network_write"})
    return requested and sandbox_network_granted(session_rules, settings, execution_mode=execution_mode)


