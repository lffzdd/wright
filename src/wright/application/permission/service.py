"""Application authorization lifecycle shared by interactive and durable calls."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path, PurePosixPath
from uuid import uuid4

from ...core.true_paths import resolved
from ...domain.gateway.permissions import PermissionRepository
from ...domain.gateway.publisher import Publisher
from ...domain.model.publication import (
    Publication,
    PublicationError,
    PublicationRequest,
)
from ...domain.model.session.authorization import AuthorizationState
from ...domain.model.session.side import main_session_id
from ...domain.model.tool import AccessTarget, ToolAccess, ToolCall
from ...domain.model.tool_names import SHELL
from ...domain.policy.permission.egress import decide_egress
from ...domain.policy.permission.resolver import PermissionPolicy
from ...domain.policy.permission.rule_names import (
    names_a_tool,
    rule_text,
    suggested_rule,
)
from ...domain.policy.permission.scope import AccessScope, path_module
from ...domain.policy.permission.settings import (
    PermissionConfiguration,
    PermissionRule,
    command_segments,
)
from ...domain.policy.permission.types import (
    AuthorizationChange,
    InvocationIdentity,
    PermissionSubject,
)
from ...domain.policy.permission.user_sites import site_rule
from .checkpoint import CheckpointParticipant
from .egress import ShellEgressPolicy, reviewed_hosts
from .publication import AuthorizedPublication, publication_roots
from .resources import resource_change
from .workflow import AuthorizationWorkflow, is_attended


class PermissionConflict(ValueError):
    pass


@dataclass(frozen=True)
class PermissionSnapshot:
    settings: PermissionConfiguration
    rules: tuple[PermissionRule, ...]
    scope: AccessScope
    version: str
    mode: str
    interaction_mode: str
    inheritance: tuple[AuthorizationState, ...]


def record_id(record: dict) -> str:
    return str(
        record.get("id")
        or hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()[:24]
    )


def _leaves_sandbox(session, tool_call: ToolCall) -> bool:
    """Whether this one command of a sandboxed session asks to run as the user would run it."""
    return session.execution_mode == "sandbox" and tool_call.name == SHELL and tool_call.arguments.get("outside_sandbox") is True


def _holds_in_copy(rule: PermissionRule) -> bool:
    """Whether an allowance still counts in a copy that is thrown away: none that opens other folders or leaves the sandbox."""
    return rule.kind == "network" or (rule.kind in {"tool", "command", "shell"} and rule.execution_mode != "host")


def _without_network_request(tool_call: ToolCall) -> ToolCall:
    if tool_call.name != SHELL or not tool_call.arguments.get("network"):
        return tool_call
    return replace(tool_call, arguments={**tool_call.arguments, "network": False})


class PermissionService:
    def __init__(self, repository: PermissionRepository, *, execution_factory=None, network_factory=None, backend_factory=None):
        self._repository = repository
        self.execution_factory = execution_factory
        self.backend_factory = backend_factory
        self._cache = {}
        self._last_promotions: dict[str, tuple[str, PermissionRule, PermissionRule]] = {}
        self._checkpoints: dict[str, CheckpointParticipant] = {}
        self.policy_updated = None
        self.network_factory = network_factory
        self.publisher: Publisher | None = None
        self.sandbox_network_policy = lambda: "ask"
        self.sandbox_package_registries = lambda: False
        self.sandbox_egress_mode = lambda: "proxy"
        # Whether sandboxed commands can connect to every server on this computer.
        self.sandbox_local_servers = lambda: False
        # Given a session's id and the folders it must keep apart from /tmp.
        self.temporary_roots: Callable[[str, tuple[Path, ...]], tuple[Path, ...]] = lambda _session, _apart: ()

    def for_background_execution(self):
        """A checkpoint-free lifecycle sharing the same authoritative repository."""
        service = PermissionService(
            self._repository, execution_factory=self.execution_factory,
            network_factory=self.network_factory, backend_factory=self.backend_factory,
        )
        service.sandbox_network_policy = self.sandbox_network_policy
        service.sandbox_package_registries = self.sandbox_package_registries
        service.sandbox_egress_mode = self.sandbox_egress_mode
        service.sandbox_local_servers = self.sandbox_local_servers
        service.temporary_roots = self.temporary_roots
        return service

    def commands_reach_registries(self) -> bool:
        """Whether sandboxed commands connect to package registries without a question."""
        return self.sandbox_package_registries() and self.sandbox_network_policy() != "deny"

    def sessionless_scope(self, workspace: Path) -> AccessScope:
        return AccessScope(
            workspace, protected=tuple(Path(path) for path in self._repository.protected_paths()), extensions=self._extensions(),
        )

    def _extensions(self) -> tuple[Path, ...]:
        return tuple(Path(path) for path in self._repository.extension_paths())

    def bind_checkpoint(self, session_id: str, participant: CheckpointParticipant) -> None:
        self._checkpoints[session_id] = participant

    def _save_checkpoint(self, session) -> None:
        participant = self._checkpoints.get(session.authorization.owner().session_id)
        if participant is not None:
            participant.save()

    def _notify(self, session, payload=None) -> None:
        if self.policy_updated is not None:
            self.policy_updated(session.authorization.owner().session_id, payload or {})

    @staticmethod
    def _records(rules: tuple[PermissionRule, ...]) -> tuple[dict, ...]:
        return tuple(rule.to_persistent() for rule in rules)

    def set_modes(self, session, *, interaction_mode=None, permission_mode=None, execution_mode=None) -> None:
        if execution_mode is not None and execution_mode not in {"sandbox", "host"}:
            raise ValueError("execution_mode must be sandbox or host")
        with self._repository.transaction(), session.authorization.locked_lineage():
            authorization = session.authorization
            before = authorization.snapshot()
            previous_execution_mode = session.execution_mode
            try:
                with self._repository.unit_of_work():
                    authorization.set_modes(
                        permission_mode=before.permission_mode
                        if permission_mode is None
                        else permission_mode,
                        interaction_mode=before.interaction_mode
                        if interaction_mode is None
                        else interaction_mode,
                    )
                    if execution_mode is not None:
                        session.execution_mode = execution_mode
                    self._save_checkpoint(session)
            except Exception:
                session.execution_mode = previous_execution_mode
                authorization.set_modes(
                    permission_mode=before.permission_mode,
                    interaction_mode=before.interaction_mode,
                )
                self._cache.clear()
                raise
            self._cache.pop(session.session_id, None)
        self._notify(session, {"session_id": session.session_id, "interaction_mode": authorization.interaction_mode,
            "permission_mode": authorization.permission_mode, "execution_mode": session.execution_mode, "effective": "next permission resolution"})

    def restore(self, session, backend) -> PermissionSnapshot:
        """Refresh current stores before any execution; checkpoint grants are seeds only."""
        with self._repository.transaction():
            snapshot = self._snapshot(session)
            origin = backend.resolve_path(str(session.workspace_dir))
            if (
                backend.metadata(origin).kind != "directory"
                or snapshot.scope.classify(origin.value).value == "forbidden"
            ):
                raise ValueError("Execution root is unavailable or protected")
            cwd = backend.resolve_path(str(session.get_cwd()))
            if backend.metadata(cwd).kind != "directory" or snapshot.scope.classify(
                cwd.value
            ).value in {"outside", "forbidden"}:
                cwd = backend.resolve_path(str(session.workspace_dir))
            session.set_cwd(Path(cwd.value))
            return snapshot

    def snapshot(self, session) -> PermissionSnapshot:
        with self._repository.transaction():
            return self._snapshot(session)

    def _snapshot(self, session) -> PermissionSnapshot:
        with session.authorization.locked_lineage() as nodes:
            for _ in range(3):
                key = self._token(session)
                cached = self._cache.get(session.session_id)
                if cached is not None and cached[0] == key:
                    return cached[1]
                snapshot = self._load_snapshot(session, nodes)
                final_key = self._token(session)
                if key[0] == final_key[0]:
                    self._cache[session.session_id] = (final_key, snapshot)
                    return snapshot
            raise PermissionConflict("Permissions changed while capturing their context")

    def _load_snapshot(self, session, nodes) -> PermissionSnapshot:
        settings, protected = self._repository.read()
        authorization = session.authorization
        session_versions = []
        run_allow: tuple[PermissionRule, ...] = ()
        run_deny: tuple[PermissionRule, ...] = ()
        for ancestor in nodes:
            if ancestor.is_overlay:
                run_allow, run_deny = (*run_allow, *ancestor.run_allow), (*run_deny, *ancestor.run_deny)
                continue
            latest, revision = self._repository.read_session(
                ancestor.session_id, self._records(ancestor.rules)
            )
            ancestor.replace_rules(PermissionRule.from_mapping(rule) for rule in latest)
            session_versions.append((ancestor.session_id, revision))
        if run_allow or run_deny:
            settings = replace(settings, allow=[*settings.allow, *run_allow], deny=[*settings.deny, *run_deny])
        states = tuple(item.snapshot() for item in nodes)
        records = tuple(rule for state in states for rule in state.rules)
        if session.environment == "copy":
            settings = replace(settings, allow=[rule for rule in settings.allow if _holds_in_copy(rule)])
            run_allow, records = (tuple(filter(_holds_in_copy, rules)) for rules in (run_allow, records))
        # A folder that was added says where to work, not which commands were confirmed.
        named = tuple(rule for rule in run_allow if rule.kind != "directory")
        modes = [(state.permission_mode, state.interaction_mode) for state in states]
        mode, interaction = authorization.combine_modes(states, settings.mode)
        if session.environment == "copy":
            # Whatever the user's mode: the copy may be changed, and nobody is there to answer or to read along.
            mode = "acceptEdits"
        directories = [
            Path(rule.resource_root(str(session.workspace_dir)))
            for rule in (*settings.allow, *records)
            if rule.kind == "directory"
        ]
        writable = tuple(
            Path(rule.resource_root(str(session.workspace_dir)))
            for rule in (*settings.allow, *records)
            if rule.kind == "directory" and "file_write" in rule.operations
        )
        files = tuple(
            Path(rule.display_target(str(session.workspace_dir)))
            for rule in (*settings.allow, *records)
            if rule.kind == "file" and rule.exact and rule.tool_name == "*" and "file_read" in rule.operations
        )
        # Files are compared in the spelling the disk has; a saved session may have another.
        scope = AccessScope(
            resolved(session.workspace_dir),
            tuple(directories),
            tuple(Path(path) for path in protected),
            resolved(session.project_root or session.workspace_dir),
            writable,
            self._temporary(session, protected),
            files,
            self._extensions(),
        )
        payload = {
            "session_revisions": session_versions,
            "revision": settings.revision,
            "settings": {
                key: [rule.to_persistent() for rule in getattr(settings, key)]
                for key in ("allow", "deny", "ask")
            },
            "run_allow": len(named),
            "session": [rule.to_persistent() for rule in records],
            "mode": mode,
            "execution_mode": session.execution_mode,
            "ancestor_modes": modes,
            "interaction": interaction,
            "workspace": str(session.workspace_dir),
            "protected": tuple(str(p) for p in scope.protected),
            "writable": tuple(str(p) for p in scope.writable_roots),
            "extensions": tuple(str(p) for p in scope.extensions),
            "project_root": str(scope.project_root),
        }
        version = hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode()
        ).hexdigest()
        snapshot = PermissionSnapshot(PermissionConfiguration.from_settings(settings, named), records, scope, version, mode, interaction, states)
        return snapshot

    def rules_without_effect(self, session) -> tuple[str, ...]:
        """Deny and ask rules that name no tool: they look like protection and are none."""
        policy = self.snapshot(session).settings
        return tuple(
            f"{rule_text(rule)} → {meant}" if (meant := suggested_rule(rule, effect)) else rule_text(rule)
            for effect in ("deny", "ask") for rule in getattr(policy, effect) if not names_a_tool(rule)
        )

    def temporary_folder(self, session) -> Path | None:
        """The session's own temporary folder, for its prompt."""
        return next((Path(path) for path in self.snapshot(session).scope.temporary), None)

    def added_folders(self, session) -> tuple[tuple[Path, bool], ...]:
        """Folders outside the project that rules open, and whether for writing, for the session's prompt."""
        scope = self.snapshot(session).scope
        return tuple(
            (folder, folder in scope.writable) for folder in dict.fromkeys(scope.additional) if not folder.is_relative_to(scope.origin)
        )

    def _temporary(self, session, protected) -> tuple[Path, ...]:
        """``protected`` as the repository gives them, without links."""
        own = {Path(session.workspace_dir), Path(session.project_root or session.workspace_dir)}
        conversation = session.authorization.conversation_id()
        # A side conversation uses the folder of its main session.
        return self.temporary_roots(main_session_id(conversation) or conversation, (*(path.resolve() for path in own), *map(Path, protected)))

    def _token(self, session):
        nodes = session.authorization.lineage()
        states = tuple(item.snapshot() for item in nodes)
        protected = self._repository.protected_paths()
        revision = self._repository.revision_token(tuple(item.session_id for item in nodes if not item.is_overlay), protected)
        return (revision, states, str(session.workspace_dir), str(session.project_root), session.execution_mode,
                self._temporary(session, protected), self._extensions())

    def validate(self, session, version: str) -> None:
        if self.snapshot(session).version != version:
            raise PermissionConflict("Permissions changed; request approval again")

    def commit(self, change: AuthorizationChange, session, *, expected_version: str | None = None) -> None:
        with self._repository.transaction(), session.authorization.locked_lineage():
            owner = session.authorization.owner()
            if expected_version is not None:
                self.validate(session, expected_version)
            self.snapshot(session)
            before = owner.rules
            try:
                with self._repository.unit_of_work():
                    for lifetime, rules in (("session", change.session_rules), ("project", change.project_rules), ("user", change.persistent_rules)):
                        stamped = tuple(replace(rule, id=uuid4().hex, lifetime=lifetime,
                            project_id=self._repository.project_identity if lifetime != "user" else "") for rule in rules)
                        for rule in stamped:
                            rule.validate_grant()
                        if lifetime == "session":
                            for rule in stamped:
                                owner.add_rule(rule)
                        elif stamped:
                            self._repository.add(self._records(stamped), lifetime)
                    if change.session_rules:
                        self._repository.write_session(owner.session_id, self._records(owner.rules))
                    self._save_checkpoint(session)
            except Exception:
                owner.replace_rules(before)
                self._cache.clear()
                raise
        self._notify(session)

    def revoke(self, session, identity: str, lifetime: str, version: str) -> None:
        with self._repository.transaction(), session.authorization.locked_lineage():
            owner = session.authorization.owner()
            self.validate(session, version)
            snapshot = self.snapshot(session)
            before = owner.rules
            try:
                with self._repository.unit_of_work():
                    if lifetime == "session":
                        if not owner.revoke(identity):
                            raise ValueError("Authorization not found")
                        self._repository.write_session(owner.session_id, self._records(owner.rules))
                    elif lifetime in {"project", "user"}:
                        stored = (*snapshot.settings.allow, *snapshot.settings.deny, *snapshot.settings.ask)
                        matched = [rule for rule in stored if rule.lifetime == lifetime and record_id(rule.to_persistent()) == identity]
                        if not matched:
                            raise ValueError("Authorization not found")
                        if any(rule.source == "builtin" for rule in matched):
                            raise ValueError("Built-in permission rules cannot be revoked")
                        self._repository.remove(identity, lifetime)
                    else:
                        raise ValueError("Unknown authorization lifetime")
                    self._save_checkpoint(session)
            except Exception:
                owner.replace_rules(before)
                self._cache.clear()
                raise
        self._notify(session)

    def move_session_rule(self, session, identity: str, version: str, *, undo: bool = False) -> str:
        """Move one exact rule between its owning session and the user file."""
        with self._repository.transaction(), session.authorization.locked_lineage():
            owner = session.authorization.owner()
            self.validate(session, version)
            snapshot = self.snapshot(session)
            before = owner.rules
            if undo:
                previous = self._last_promotions.get(owner.session_id)
                if previous is None or previous[0] != identity or previous[2] not in snapshot.settings.allow:
                    raise ValueError("This promotion is no longer available to undo")
                token, original, promoted = previous
                if any(rule.id == original.id for rule in before):
                    raise ValueError("The original session rule already exists")
            else:
                original = next((rule for rule in before if rule.id == identity), None)
                if original is None or original.lifetime != "session" or original.kind == "shell":
                    raise ValueError("Choose a rule owned by this session")
                changes = {"root": str(Path(session.workspace_dir).resolve()), "root_kind": "absolute"} if (
                    original.root_kind == "workspace"
                ) else {}
                promoted = replace(original, id=uuid4().hex, lifetime="user", project_id="", **changes)
                promoted.validate_grant()
                token = uuid4().hex

            try:
                with self._repository.unit_of_work():
                    if undo:
                        self._repository.remove(promoted.id, "user")
                        owner.add_rule(original)
                    else:
                        self._repository.add(self._records((promoted,)), "user")
                        owner.revoke(original.id)
                    self._repository.write_session(owner.session_id, self._records(owner.rules))
                    self._save_checkpoint(session)
            except Exception:
                owner.replace_rules(before)
                self._cache.clear()
                raise
            if undo:
                self._last_promotions.pop(owner.session_id, None)
            else:
                self._last_promotions[owner.session_id] = (token, original, promoted)
        self._notify(session)
        return token

    def execution_guard(self, session, baseline: PermissionSnapshot, grant=None, *, started: bool = True):
        """Permit additions; removals and hard-policy changes invalidate live work.

        A stricter mode is about what comes next, so work that has ``started``
        goes on, except in Plan and Ask, where nothing may change. So does what
        a person approved. What only the earlier mode let through does not start.
        """

        execution_mode = session.execution_mode

        def validate():
            if session.execution_mode != execution_mode:
                raise PermissionConflict("Execution mode changed")
            current = self.snapshot(session)
            for name in ("deny", "ask"):
                if getattr(current.settings, name) != getattr(baseline.settings, name):
                    raise PermissionConflict("Authorization restrictions changed")
            if current.interaction_mode != baseline.interaction_mode or not _mode_allows(current.mode, baseline.mode, started):
                raise PermissionConflict("Permission mode changed")
            if current.scope.protected != baseline.scope.protected:
                raise PermissionConflict("Protected boundaries changed")
            if (current.scope.origin, current.scope.project_root) != (
                baseline.scope.origin, baseline.scope.project_root
            ):
                raise PermissionConflict("Execution boundaries changed")
            if not set(baseline.scope.writable_roots) <= set(current.scope.writable_roots):
                raise PermissionConflict("Writable boundaries changed")
            previous = {
                json.dumps(rule.to_persistent(), sort_keys=True)
                for rule in (*baseline.rules, *baseline.settings.allow)
                if grant is None or rule.kind == "directory" or _shell_depends_on(rule, grant)
            }
            latest = {
                json.dumps(rule.to_persistent(), sort_keys=True)
                for rule in (*current.rules, *current.settings.allow)
            }
            if not previous.issubset(latest):
                raise PermissionConflict("Authorization was revoked")

        return validate

    def reference_roots(self, session) -> list[str]:
        snapshot = self.snapshot(session)
        files = [
            path_module(rule.resource_root(str(session.workspace_dir))).join(
                rule.resource_root(str(session.workspace_dir)), rule.pattern
            )
            for rule in (*snapshot.rules, *snapshot.settings.allow)
            if rule.kind == "file" and rule.exact and "file_read" in rule.operations
        ]
        return [*(str(root) for root in snapshot.scope.additional), *files]

    def authorize(self, session, tool_call, subject, *, backend, workflow=None, cwd=None, scope=None, identity=None, requires_execution=False, requires_network=False, cancelled=lambda: False):
        """The sole approval, commit, and permit-issuance workflow."""
        template = workflow or AuthorizationWorkflow()
        snapshot = self.snapshot(session) if session is not None else None
        attended = is_attended(template.approval_handler)
        if snapshot is not None:
            handler = template.approval_handler
            binder = getattr(handler, "with_validator", None)
            if callable(binder):
                handler = binder(self.execution_guard(session, snapshot))
            leaves_sandbox = _leaves_sandbox(session, tool_call)
            if leaves_sandbox:
                tool_call = _without_network_request(tool_call)  # there is no proxy to ask for
            active = AuthorizationWorkflow(PermissionPolicy(snapshot.settings), handler, template.interaction_handler,
                execution_mode="host" if leaves_sandbox else session.execution_mode, leaves_sandbox=leaves_sandbox, batch=template.batch, reviewer=template.reviewer, attended=attended,
                review=partial(template.reviewer.review, session, cancelled=cancelled) if template.reviewer is not None else None)
            scope = snapshot.scope
            if not attended and session.execution_mode == "sandbox" and self.sandbox_egress_mode() == "proxy":
                # That request is a question to a person. Where nobody can answer it, the
                # command still runs and reaches the hosts that need no question.
                tool_call = _without_network_request(tool_call)
        else:
            active = template
        identity = identity or InvocationIdentity(session.session_id if session is not None else "", tool_call.id, tool_call.id,
            getattr(session, "agent_task_id", None))
        resolution = active.resolve(tool_call, subject, backend=backend, scope=scope, identity=identity,
            cwd=cwd or backend.cwd(), session_rules=snapshot.rules if snapshot else (),
            permission_mode=snapshot.mode if snapshot else None, interaction_mode=snapshot.interaction_mode if snapshot else "agent")
        if resolution.decision != "allow" or resolution.grant is None:
            return AuthorizedInvocation(resolution, snapshot, scope)
        with self._repository.transaction(), (session.authorization.locked_lineage() if session is not None else nullcontext()):
            if snapshot is not None:
                self.execution_guard(session, snapshot, started=resolution.source == "approval")()
                if resolution.changes != AuthorizationChange():
                    self.commit(resolution.changes, session, expected_version=self.snapshot(session).version)
                snapshot = self.snapshot(session)
            elif resolution.changes != AuthorizationChange():
                raise PermissionError("Remembered authorization requires a session")
            # The version is an optimistic concurrency token for approval and
            # commit. An issued invocation remains valid across additive grants,
            # but must still observe revocation and changed restrictions.
            validator = self.execution_guard(session, snapshot) if snapshot else None
            grant = replace(resolution.grant, policy_version=snapshot.version if snapshot else "",
                            publication=getattr(subject, "publication", None))
            resolution = replace(resolution, grant=grant)
            execution = None
            if requires_execution:
                if self.execution_factory is None:
                    raise RuntimeError("An authorized execution factory must be injected")
                options = {}
                if "shell" in grant.operations and grant.execution_mode == "sandbox":
                    options["egress"] = self._egress_policy(session, grant, template, tool_call, scope, cancelled)
                execution = self.execution_factory(backend, grant, validator=validator,
                    process_validator=self.execution_guard(session, snapshot, grant) if snapshot else None, **options)
            network = None
            if requires_network:
                if self.network_factory is None:
                    raise RuntimeError("An authorized network factory must be injected")
                network = self.network_factory(grant, validator=validator)
            final_scope = snapshot.scope if snapshot else scope
            publication = None
            if grant.publication is not None and self.publisher is not None:
                publication = AuthorizedPublication(self.publisher, grant, final_scope, validator)
            return AuthorizedInvocation(resolution, snapshot, final_scope, execution, network, validator, publication)

    def plan_publication(self, request: PublicationRequest, *, cwd: Path, scope: AccessScope) -> Publication:
        """What a push or pull request would send. Contacts nothing."""
        if self.publisher is None:
            raise PublicationError("Wright cannot push or open pull requests in this run")
        return self.publisher.plan(request, cwd=cwd, roots=publication_roots(scope),
                                   project_root=Path(scope.project_root) if scope.project_root else None)

    def reviews(self, session) -> bool:
        """Whether ``auto`` is in force, so that a model may answer this session's questions."""
        return self.snapshot(session).mode == "auto"

    def host_rule(self, session, host: str, port: int, private: bool) -> str:
        """What the rules now in force say about a host: ``allow``, ``deny``, ``ask`` or, when none decides, nothing."""
        snapshot = self.snapshot(session)
        decision = decide_egress(host, port, private=private, settings=snapshot.settings, session_rules=snapshot.rules)
        return decision.verdict if decision.rule is not None else ""

    def site_rule(self, session, site: str) -> str:
        """The same about a website in the user's own browser."""
        snapshot = self.snapshot(session)
        return site_rule(site, snapshot.settings, snapshot.rules)

    def _egress_policy(self, session, grant, workflow, tool_call, scope, cancelled) -> ShellEgressPolicy:
        """Per-host decisions for this command's egress proxy, from live rules."""
        if session is not None:
            def rules():
                current = self.snapshot(session)
                return current.settings, current.rules, current.scope

            def commit(change):
                self.commit(change, session)
        else:
            def rules():
                return workflow.policy.settings, (), scope
            commit = None
        handler = workflow.approval_handler
        # A command that serves a port goes on in the background as well.
        background = tool_call.arguments.get("run_in_background") is True or bool(getattr(grant, "listen_ports", ()))
        approve = None
        if handler is not None and not background:
            approve = getattr(handler, "during_run", None) or handler
        if session is not None and workflow.reviewer is not None and not background:
            approve = reviewed_hosts(
                partial(workflow.reviewer.review, session, cancelled=cancelled), approve,
                in_force=lambda: self.reviews(session), attended=is_attended(handler), user_allowed=workflow.reviewer.user_allowed,
            )
        return ShellEgressPolicy(
            grant, rules=rules, approve=approve, commit=commit, tool_call=tool_call,
            network_policy=(lambda: "deny") if session is not None and session.environment == "copy" else self.sandbox_network_policy,
            package_registries=self.sandbox_package_registries,
            user_links=session.authorization.user_links if session is not None else tuple,
        )

    def grant_resource(self, session, backend, resource, lifetime, expected_version):
        with self._repository.transaction():
            self.validate(session, expected_version)
            change = resource_change(session, backend, self.snapshot(session), resource, lifetime)
            self.commit(change, session, expected_version=expected_version)

    def read_file(self, session, backend, path, *, max_bytes: int) -> bytes:
        subject = PermissionSubject("read", False,
            lambda args: ToolAccess(frozenset({"file_read"}), (AccessTarget("file", args["file"], "file_read", kind="file"),)), lambda _: None)
        invocation = self.authorize(session, ToolCall("read", {"file": str(path)}, "reference"), subject,
            backend=backend, requires_execution=True)
        if invocation.execution is None:
            raise PermissionError(invocation.resolution.reason)
        try:
            return invocation.execution.read_bytes(backend.resolve_path(str(path)), limit=max_bytes)
        finally:
            invocation.execution.close()


_MODE_FREEDOM = {"plan": 0, "default": 1, "acceptEdits": 2, "auto": 3, "bypass": 4}


def _mode_allows(current: str, baseline: str, started: bool) -> bool:
    """Whether work decided under ``baseline`` holds in the mode ``current``."""
    if current == baseline:
        return True
    return current != "plan" if started else _MODE_FREEDOM[current] >= _MODE_FREEDOM[baseline]


def _shell_depends_on(rule: PermissionRule, grant) -> bool:
    """Whether revoking this rule withdraws what let this Shell command start."""
    if rule.tool_name != "shell":
        return False
    if rule.kind == "sandbox_network":
        return bool(grant.network_enabled)
    if rule.kind == "command":
        programs = command_segments(grant.command or "", sandboxed=True) or ()
        return PurePosixPath(rule.argv[0]).name in {PurePosixPath(argv[0]).name for argv in programs}
    return rule.kind == "tool" or (rule.kind == "shell" and rule.pattern == grant.command)


@dataclass(frozen=True)
class AuthorizedInvocation:
    resolution: object
    snapshot: PermissionSnapshot | None
    scope: AccessScope
    execution: object = None
    network: object = None
    validator: object = None
    publication: object = None
