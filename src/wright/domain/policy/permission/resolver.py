"""Single permission policy and invocation-authority resolver."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from ...gateway.execution import ExecutionPath, PathResolver
from ...model.mcp import mcp_server_of
from ...model.tool import (
    APPROVED_SITE,
    CHOSEN_PROVIDER,
    SAVES_MEMORY,
    ToolAccess,
    ToolCall,
)
from ...model.tool_names import (
    BROWSER_OPEN,
    SHELL,
    WEB_FETCH,
    WEB_SEARCH,
    names_tool,
)
from .approval import (
    ResolvedTarget,
)
from .auto_review import STOCK_ASK_RULES, is_sensitive_file, reviewable_question
from .documentation import is_documentation
from .hosts import ip_literal, is_loopback, normalize_host
from .limits import ASK_OPERATIONS, PLAN_OPERATIONS
from .package_registries import is_package_registry
from .read_only import read_only_program
from .sandboxed_caution import sandbox_settles
from .scope import AccessScope, PathClass, is_under, path_module
from .settings import (
    STOCK_PUSH_ASK,
    UNKNOWN_TEXT,
    MatchContext,
    PermissionConfiguration,
    PermissionRule,
    PermissionSettings,
    command_dialect,
    command_segments,
    direct_command_argv,
    network_destination,
    parse_http_origin,
    relative_to_root,
)
from .types import (
    AccessTarget,
    AuthorizationChange,
    GrantTarget,
    InvocationGrant,
    InvocationIdentity,
    NetworkTarget,
    PermissionDecision,
    PermissionResolution,
    PermissionSubject,
)
from .user_links import is_named_link
from .user_sites import site_of

_Outcome = tuple[PermissionDecision, str, str, str, dict[str, str]]
_NETWORK = frozenset({"network_read", "network_write"})


@dataclass(frozen=True)
class _Call:
    """One invocation as the policy stages see it."""

    access: ToolAccess  # as the tool declared it
    effective: ToolAccess  # after capability grants (sandbox network) are applied
    tool_name: str
    subject: str
    in_scope: bool
    context: MatchContext | None
    session_rules: tuple[PermissionRule, ...]
    settings: PermissionConfiguration | None
    ceiling: str | None  # "ask" or "plan": operations above it are denied
    mode: str | None  # fallback for calls no rule decides; None under a plan ceiling

    @property
    def execution_mode(self) -> str:
        return self.context.execution_mode if self.context is not None else ""

    @property
    def requests_sandbox_network(self) -> bool:
        operations = self.access.operations
        return "shell" in operations and bool(operations & _NETWORK) and self.execution_mode == "sandbox"


def _ceiling(call: _Call) -> _Outcome | None:
    """Ask and Plan are hard ceilings; no later stage can widen them.

    A command that only reads stays below them, as reading a file does.
    """

    if call.ceiling is None:
        return None
    limit = ASK_OPERATIONS if call.ceiling == "ask" else PLAN_OPERATIONS
    operations = call.access.operations
    if "unknown" not in operations and operations <= limit:
        return None
    if _only_reads(call):
        return None
    if call.ceiling == "ask":
        return "deny", "Ask mode blocks this operation", "mode", "permission.ask_denied", {}
    return "deny", "Plan mode blocks this operation", "mode", "permission.plan_denied", {}


def _restrictions(call: _Call) -> _Outcome | None:
    """Configured deny, then ask, rules.

    A command whose text does not tell whether a deny rule covers it is a question.
    """

    settings = call.settings
    if settings is None:
        return None
    params = {"tool_name": call.tool_name, "subject": call.subject}
    denies = _matching(settings.deny, call.tool_name, call.subject, effect="deny", context=call.context)
    if any(rule.certain(call.subject) for rule in denies):
        return ("deny", f"Matched a deny rule: {call.tool_name}({call.subject})",
                "rule_config", "permission.deny_rule", params)
    if any(rule.source != "builtin" or not sandbox_settles(rule.pattern, call.subject, call.context) for rule in denies):
        return ("ask", f"Part of this command is only known when it runs, so a deny rule may cover it: {call.subject}",
                "rule_config", "permission.unclear_command", params)
    ask = settings.ask
    if _named_for_run(call, settings):
        # Whoever starts a run and names the command has confirmed it. Ask rules
        # of the user's own still hold; those that come with Wright are only caution.
        ask = tuple(rule for rule in ask if _rule_text(rule) not in STOCK_ASK_RULES)
    ask = tuple(rule for rule in ask if _rule_text(rule) not in STOCK_ASK_RULES
                or not sandbox_settles(rule.pattern, call.subject, call.context))
    if asking := _matching(ask, call.tool_name, call.subject, effect="ask", context=call.context):
        params["rule"] = _shown_rule(asking[0])
        return ("ask", f"Matched an ask rule and needs confirmation: {call.tool_name}({call.subject})",
                "rule_config", "permission.ask_rule", params)
    return None


def _named_for_run(call: _Call, settings: PermissionConfiguration) -> bool:
    """Whether the run's own rules name the call, or every program of it that Wright's ask rules are about."""
    if not settings.run_allow:
        return False
    if _matches(settings.run_allow, call.tool_name, call.subject, effect="allow", context=call.context):
        return True
    if call.tool_name != SHELL or call.context is None:
        return False
    cautions = [rule for rule in settings.ask if _rule_text(rule) in STOCK_ASK_RULES]
    programs = command_segments(call.subject, dialect=command_dialect(call.context.cwd))
    return bool(programs) and not any(UNKNOWN_TEXT in words for words in programs) and all(
        any(_pattern_allows(rule, words) for rule in settings.run_allow)
        for words in programs if _matches(cautions, SHELL, shlex.join(words), effect="ask", context=call.context)
    )


def _pattern_allows(rule: PermissionRule, words: tuple[str, ...], *, outside: bool = False) -> bool:
    """Whether a written ``shell(...)`` rule, or with ``outside`` an ``outside_sandbox(...)`` one, allows one program of a longer command line."""
    if rule.kind != "shell" or rule.exact or outside != (rule.execution_mode == "host") or UNKNOWN_TEXT in words:
        return False
    context = MatchContext(execution_mode="host") if outside else None
    return rule.matches(SHELL, shlex.join(words), effect="allow", context=context)


def _publication(call: _Call) -> _Outcome | None:
    """A push or pull request runs with the user's sign-in, outside the sandbox.

    Only an approval remembered for this exact destination, or bypass for the
    project's own ``origin``, answers it; a general rule for the tool does not.
    Deny and ask rules for the equivalent command, and deny rules for the host,
    come first.
    """
    if "publish" not in call.access.operations:
        return None
    deny = call.settings.deny if call.settings is not None else ()
    for target in call.access.targets:
        parts = urlsplit(target.value)
        host = normalize_host(parts.hostname or "")
        context = MatchContext(network_host=host or "", network_port=parts.port or 0)
        if host is None or _matches(deny, SHELL, call.subject, effect="deny", context=context):
            return ("deny", f"Matched a deny rule: {call.subject}", "rule_config", "permission.deny_rule",
                    {"tool_name": call.tool_name, "subject": call.subject})
    params = {"tool_name": call.tool_name, "subject": call.subject}
    settings = call.settings
    asks = [rule for rule in (settings.ask if settings is not None else ()) if rule.pattern != STOCK_PUSH_ASK]
    if asking := _matching(asks, SHELL, call.subject, effect="ask", context=call.context):
        params["rule"] = _shown_rule(asking[0])
        return "ask", f"Matched an ask rule and needs confirmation: {call.subject}", "rule_config", "permission.ask_rule", params
    remembered = [rule for rule in (*call.session_rules, *(settings.allow if settings is not None else ()))
                  if rule.kind == "publication"]
    if _matches(remembered, call.tool_name, call.subject, effect="allow", context=call.context):
        return "allow", f"You allowed this destination: {call.subject}", "rule_config", "permission.publish_rule", params
    if call.mode == "bypass" and call.context is not None and call.context.own_destination:
        return "allow", "Pushes and pull requests to the project's own repository are enabled", "mode", "permission.bypass_publish", {}
    return "ask", "This push or pull request needs your approval", "policy", "permission.publish", {}


def _user_browser(call: _Call) -> _Outcome | None:
    """A website in the person's own browser, where it takes the agent for them.

    Only their approval, or a rule about that website there, opens it: no mode, no
    other rule and no link they wrote does. A script of the agent's own is asked
    about as in any website, except where the mode asks about none.
    """
    if "user_browser" not in call.access.operations:
        return None
    if "network_write" in call.access.operations and APPROVED_SITE not in call.access.risk_flags:
        return ("allow", "You allowed this website", "mode", "permission.approved_site", {}) if call.mode == "bypass" else None
    rules = (*call.session_rules, *(call.settings.allow if call.settings is not None else ()))
    if APPROVED_SITE in call.access.risk_flags or _matches(
            [rule for rule in rules if rule.kind == "website"], call.tool_name, call.subject, effect="allow", context=call.context):
        return "allow", "You allowed this website", "rule_config", "permission.approved_site", {}
    site = call.context.site if call.context is not None else call.subject
    return ("ask", f"The agent wants to use {site} in your own browser, signed in as you", "policy",
            "permission.user_site", {"site": site, "url": call.subject})


def _git_control(call: _Call) -> _Outcome | None:
    # Git runs what these files name. Neither a rule nor a mode may write them
    # silently, or a later git call becomes arbitrary code.
    if "file_write" in call.access.operations and GIT_CONTROL_FLAG in call.access.risk_flags:
        return "ask", "Writing Git configuration or hooks needs approval for this invocation", "policy", "permission.git_control", {}
    return None


def _sandbox_network(call: _Call) -> _Outcome | None:
    # A remembered sandbox-network grant is applied when the call is built
    # (see ``effective``); without one, network use needs this approval.
    if call.requests_sandbox_network and call.effective.operations & _NETWORK:
        return "ask", "This command requests network access", "policy", "permission.network_requested", {}
    return None


def _unknown_effects(call: _Call) -> _Outcome | None:
    if "unknown" in call.effective.operations:
        return "ask", "Unknown or undeclared external effects need approval for this invocation", "policy", "permission.unknown_operation", {}
    return None


def _allow_rules(call: _Call) -> _Outcome | None:
    """Remembered and configured grants; every lifetime is one rule set here."""

    context = call.context
    files = context.files if context is not None else ()
    rules = tuple(
        rule for rule in (*call.session_rules, *(call.settings.allow if call.settings else ()))
        if rule.kind != "sandbox_network" and (call.in_scope or rule.kind != "tool" or not files)
    )
    if context is not None and context.leaves_sandbox:
        # What was allowed inside the sandbox, a whole tool included, says nothing about outside.
        rules = tuple(rule for rule in rules if rule.kind in {"shell", "command"} and rule.execution_mode == "host")
    contexts = tuple(replace(context, files=(file,)) for file in files) if files else (context,)
    allowed = all(_matches(rules, call.tool_name, call.subject, effect="allow", context=item) for item in contexts)
    if files and not call.effective.operations <= {operation for _, operation in files}:
        # The call does more than touch these files; only a tool grant covers that.
        tools = [rule for rule in rules if rule.kind == "tool"]
        allowed = _matches(tools, call.tool_name, call.subject, effect="allow", context=context)
    if not allowed:
        return None
    return ("allow", f"Matched an allow rule: {call.tool_name}({call.subject})",
            "rule_config", "permission.allow_rule", {"tool_name": call.tool_name, "subject": call.subject})


def _hook_asks(call: _Call) -> _Outcome | None:
    """A hook of the person's wants them to decide, whatever a rule or the mode would allow."""
    if call.context is None or call.context.hook_answer[0] != "ask":
        return None
    reason = call.context.hook_answer[1]
    return "ask", f"A hook wants you to decide: {reason}".rstrip(": "), "hook", "permission.hook_ask", {"reason": reason}


def _beside_task(call: _Call) -> _Outcome | None:
    """What a command changes is not known beforehand, and the other task may need the same files."""
    if call.context is None or not call.context.beside_task or call.context.read_only or call.mode == "bypass":
        return None
    return ("ask", "Another task is working in this directory, and this command may change files it uses", "policy",
            "permission.beside_task", {})


def _hook_allows(call: _Call) -> _Outcome | None:
    """A hook answers for the person, inside the session's scope and after every rule that asks or refuses."""
    if call.context is None or call.context.hook_answer[0] != "allow" or not call.in_scope:
        return None
    return "allow", "A hook allowed this call", "hook", "permission.hook_allow", {}


def _named_link(call: _Call) -> _Outcome | None:
    """The user's own message holds this link, so reading or opening it is what they asked for."""
    if call.context is None or not call.context.named_link or not call.effective.operations <= {"network_read", "operate_page"}:
        return None
    return "allow", "You gave this link", "default", "permission.named_link", {}


def _documentation(call: _Call) -> _Outcome | None:
    if call.context is None or not call.context.documentation or call.effective.operations != frozenset({"network_read"}):
        return None
    return "allow", "Official documentation", "default", "permission.documentation", {}


def _local_service(call: _Call) -> _Outcome | None:
    """A request to a server on this computer, where a command may send it without a question."""
    if call.context is None or not call.effective.operations <= _NETWORK:
        return None
    service = call.context.local_service
    if service == "session":
        return "allow", "A command of this session serves this address", "default", "permission.own_service", {}
    if service == "commands" and call.mode in {"acceptEdits", "bypass"}:
        return "allow", "Commands may reach servers on this computer in this mode", "mode", "permission.local_service", {}
    return None


def _package_registry(call: _Call) -> _Outcome | None:
    """Reading what a registry offers, such as the newest version, where a command may do it without a question."""
    if call.context is None or not call.context.package_registry or call.effective.operations != frozenset({"network_read"}):
        return None
    if call.mode not in {"acceptEdits", "bypass"}:
        return None
    return "allow", "Commands may reach package registries in this mode", "mode", "permission.package_registry", {}


def _web_search(call: _Call) -> _Outcome | None:
    """The words of a search go only to the search service of the settings, and never with private memory in them."""
    if call.tool_name != WEB_SEARCH or call.effective.operations != frozenset({"network_read"}):
        return None
    if call.mode not in {"acceptEdits", "bypass"}:
        return None
    return "allow", "Searching the web needs no question in this mode", "mode", "permission.web_search", {}


def _read_only_command(call: _Call) -> _Outcome | None:
    """A sandboxed, offline command made only of known readers needs no prompt.

    Deny and ask rules, Plan/Ask ceilings and network requests are decided
    before this stage; the sandbox still limits what the command can read.
    """
    if not _only_reads(call) or (call.settings is not None and not call.settings.read_only_commands):
        return None
    return "allow", "Read-only command in the sandbox", "default", "permission.read_only_command", {}


def _only_reads(call: _Call) -> bool:
    context = call.context
    if context is None or not context.read_only or context.leaves_sandbox or call.execution_mode != "sandbox":
        return False
    return call.in_scope and call.access.operations == call.effective.operations == frozenset({"shell"})


def _open_read(call: _Call) -> _Outcome | None:
    """A file elsewhere on this computer that ``cat`` in the sandbox would show without a question.

    Asking about the file tools alone would protect nothing. Sign-ins and other
    closed places are not open to commands either, so those are still asked about.
    """
    if call.context is None or not call.context.open_read or call.execution_mode != "sandbox":
        return None
    if call.effective.operations != frozenset({"file_read"}):
        return None
    if call.settings is not None and not call.settings.read_only_commands:
        return None
    return "allow", "Commands in the sandbox can read this too", "default", "permission.open_read", {}


def _session_temp(call: _Call) -> _Outcome | None:
    """File tools may write to the session's own temporary folder without asking."""
    if call.context is None or not call.context.session_temp or not call.in_scope:
        return None
    if not call.effective.operations <= {"file_read", "file_write"}:
        return None
    return "allow", "The session's temporary folder", "default", "permission.session_temp", {}


# What each mode allows inside the session scope when no rule decided:
# (modes, operations the call must stay within, reason, display code).
_MODE_FALLBACK = (
    (frozenset({"acceptEdits", "auto", "bypass"}), frozenset({"file_read", "file_write"}),
     "Workspace editing is enabled", "permission.accept_edits"),
    # The sandbox keeps an offline command to the files that may be edited anyway,
    # so asking about it would protect nothing. Auto mode has its reviewer read it.
    (frozenset({"acceptEdits"}), frozenset({"shell", "local_server"}),
     "Commands in the sandbox are enabled", "permission.sandboxed_command"),
    # Subagents, loops and commands of this session: what each of them does is
    # judged by itself. Auto mode has its reviewer look at a new subagent's task.
    (frozenset({"default", "acceptEdits"}), frozenset({"internal_read", "execution_control"}),
     "It only starts or stops work inside this session", "permission.session_control"),
    # Durable writes (schedules, removing a memory) outlive this boundary, so
    # persistent_write is absent. ``_saved_memory`` lets saving one through.
    (frozenset({"bypass"}), frozenset({"shell", "local_server", "internal_read", "execution_control", "plan_update", "user_interaction",
                                      "external_unknown"}),
     "Sandbox command approval is disabled", "permission.bypass_allow"),
)


def _mode_fallback(call: _Call) -> _Outcome | None:
    if call.mode is None or not call.in_scope:
        return None
    # Modes remove confirmations inside a boundary; a host Shell has none.
    if "shell" in call.effective.operations and call.execution_mode == "host":
        return None
    if call.mode == "auto" and call.context is not None and any(
        operation == "file_write" and is_sensitive_file(relative_to_root(path, call.context.session_origin) or path)
        for path, operation in call.context.files
    ):
        return None
    for modes, operations, reason, code in _MODE_FALLBACK:
        if call.mode in modes and call.effective.operations <= operations:
            return "allow", reason, "mode", code, {}
    return None


def _reaches_public_host(call: _Call) -> bool:
    destination = network_destination(call.context)
    return destination is not None and not destination[2]


def _in_own_network(call: _Call) -> bool:
    destination = network_destination(call.context)
    if destination is None or not destination[2]:
        return False
    literal = ip_literal(destination[0])
    return literal is not None and not literal.is_loopback


def _bypass_network(call: _Call) -> _Outcome | None:
    """Full auto with network lets commands reach any public host, so requests and websites need no question either."""
    if call.mode != "bypass" or not call.effective.operations <= _NETWORK | {"operate_page"} or not _reaches_public_host(call):
        return None
    if not sandbox_network_granted(call.session_rules, call.settings, execution_mode=call.execution_mode):
        return None
    return "allow", "Network access is enabled in this mode", "mode", "permission.bypass_network", {}


def _chosen_image_model(call: _Call) -> _Outcome | None:
    """The person picked the provider for this in the settings, so where a mode allows edits it needs no question."""
    if CHOSEN_PROVIDER not in call.access.risk_flags or not call.in_scope or call.mode not in {"acceptEdits", "auto", "bypass"}:
        return None
    if not call.effective.operations <= {"network_write", "file_read", "file_write"}:
        return None
    return "allow", "You chose this image model in the settings", "mode", "permission.image_model_chosen", {}


def _saved_memory(call: _Call) -> _Outcome | None:
    """Being asked each time makes people switch memory off. What did not come from the user is held back by memory itself."""
    if SAVES_MEMORY not in call.access.risk_flags or call.mode not in {"acceptEdits", "auto", "bypass"}:
        return None
    if not call.in_scope or not call.effective.operations <= {"persistent_write"}:
        return None
    return "allow", "Saving to memory; you can change or remove it there", "mode", "permission.saved_memory", {}


_DEFAULT_ALLOW = frozenset({"file_read", "internal_read", "plan_update"})


def _default(call: _Call) -> _Outcome:
    operations = call.effective.operations
    if call.context is not None and call.context.leaves_sandbox:
        return "ask", "This command wants to run outside the sandbox", "policy", "permission.outside_sandbox", {}
    if not call.in_scope and operations & {"file_read", "file_write"}:
        return "ask", "The target is outside this session's access scope", "scope", "permission.outside_scope", {}
    if CHOSEN_PROVIDER in call.access.risk_flags:
        return ("ask", "The agent wants to make an image with the model you chose in the settings, which may cost money", "policy",
                "permission.image_model", {})
    if operations == {"operate_page"}:
        return "allow", "A page this conversation serves or already opened", "default", "permission.own_page", {}
    if "operate_page" in operations and APPROVED_SITE in call.access.risk_flags:
        return "allow", "You allowed this website", "default", "permission.approved_site", {}
    if "operate_page" in operations and _reaches_public_host(call):
        if "network_write" in operations:
            return ("ask", f"The agent wants to run a script of its own in a website, which can send data anywhere: {call.subject}",
                    "policy", "permission.website_script", {"url": call.subject})
        return ("ask", f"The agent wants to open and use this website: {call.subject}", "policy", "permission.website",
                {"url": call.subject})
    if "operate_page" in operations and _in_own_network(call):
        return ("ask", f"This page is on another device in your network: {call.subject}", "policy", "permission.network_page",
                {"url": call.subject})
    if "operate_page" in operations:
        return ("ask", f"Another program on this computer serves this page: {call.subject}", "policy", "permission.other_page",
                {"url": call.subject})
    if call.in_scope and operations <= _DEFAULT_ALLOW:
        return "allow", "The default policy allows in-scope reads and internal queries", "default", "permission.default_allow", {}
    if "local_server" in operations and call.context is not None:
        # Approved like any command; the question only says what it will do.
        ports = ", ".join(call.context.ports)
        return ("ask", f"This command wants to serve on this computer's port {ports}", "policy", "permission.local_server",
                {"ports": ports})
    if operations == {"external_unknown"}:
        # What an MCP tool does is up to its server; a rule or bypass answers for it.
        return ("ask", f"What this tool of a connected server does is not known to Wright: {call.subject}", "policy",
                "permission.external_tool", {"tool_name": call.tool_name, "subject": call.subject})
    return "ask", "This operation needs approval", "policy", "permission.needs_approval", {}


# Stages that only narrow come first, so nothing after them can widen a deny
# or an ask; the first stage with an answer decides.
_STAGES = (_ceiling, _restrictions, _hook_asks, _beside_task, _publication, _user_browser, _git_control, _sandbox_network, _unknown_effects,
           _allow_rules, _hook_allows, _named_link, _documentation, _local_service, _package_registry, _web_search, _read_only_command,
           _open_read, _session_temp, _mode_fallback, _chosen_image_model, _saved_memory, _bypass_network)


class PermissionPolicy:
    """Hard policy layer; tool names and arguments remain outside this class."""

    def __init__(self, settings: PermissionSettings | None = None):
        self.settings = PermissionConfiguration.from_settings(settings) if isinstance(settings, PermissionSettings) else settings

    def evaluate(
        self,
        access: ToolAccess,
        *,
        tool_name: str,
        subject: str,
        in_scope: bool,
        context: MatchContext | None = None,
        session_rules: tuple[PermissionRule, ...] = (),
        interaction_mode: str = "agent",
        permission_mode: str | None = None,
    ) -> _Outcome:
        """Return decision, English reason, source, display code, and display params."""

        call = self._call(access, tool_name=tool_name, subject=subject, in_scope=in_scope, context=context,
                          session_rules=session_rules, interaction_mode=interaction_mode, permission_mode=permission_mode)
        for stage in _STAGES:
            outcome = stage(call)
            if outcome is not None:
                return outcome
        return _default(call)

    def _call(self, access, *, tool_name, subject, in_scope, context, session_rules, interaction_mode, permission_mode) -> _Call:
        settings = self.settings
        mode = permission_mode or (settings.mode if settings is not None else "default")
        ceiling = "ask" if interaction_mode == "ask" else "plan" if "plan" in {interaction_mode, mode} else None
        call = _Call(access, access, tool_name, subject, in_scope, context, session_rules, settings, ceiling,
                     None if "plan" in {interaction_mode, mode} else mode)
        if call.requests_sandbox_network and sandbox_network_granted(session_rules, settings, execution_mode="sandbox"):
            # The grant covers the network part only; the command itself is
            # still judged as an offline Shell call.
            call = replace(call, effective=replace(access, operations=access.operations - _NETWORK))
        return call

    def reviewable(self, reason_code: str, *, tool_name: str, subject: str, context: MatchContext | None,
                   permission_mode: str | None) -> bool:
        """Whether ``auto`` is in force and leaves this question to the reviewer."""
        settings = self.settings
        if (permission_mode or (settings.mode if settings is not None else "default")) != "auto":
            return False
        if settings is None:
            return reviewable_question(reason_code)
        asks = _matching(settings.ask, tool_name, subject, effect="ask", context=context)
        denies = _matching(settings.deny, tool_name, subject, effect="deny", context=context)
        return reviewable_question(
            reason_code, tuple(map(_rule_text, asks)), own_deny=any(rule.source != "builtin" for rule in denies),
        )

    def apply(
        self,
        access: ToolAccess,
        *,
        tool_name: str,
        subject: str,
        in_scope: bool,
        context: MatchContext | None = None,
        session_rules: tuple[PermissionRule, ...] = (),
        interaction_mode: str = "agent",
        permission_mode: str | None = None,
    ) -> tuple[PermissionDecision, str, str, str, dict[str, str]]:
        return self.evaluate(
            access,
            tool_name=tool_name,
            subject=subject,
            in_scope=in_scope,
            context=context,
            session_rules=session_rules,
            interaction_mode=interaction_mode,
            permission_mode=permission_mode,
        )



def _commands_read(targets: tuple[ResolvedTarget, ...], backend: PathResolver | None) -> bool:
    """Whether a sandboxed command can read every target that is outside the session's folders."""
    readable = getattr(backend, "commands_read", None)
    if not callable(readable):
        return False
    return all(
        item.path is not None and readable(item.path)
        for item in targets if item.classification not in {PathClass.IN_ORIGIN, PathClass.IN_GRANTED}
    )


@dataclass(frozen=True)
class PreparedPermission:
    arguments: dict
    access: ToolAccess
    targets: tuple[ResolvedTarget, ...]
    cwd: ExecutionPath
    identity: InvocationIdentity
    scope: AccessScope
    remember_rule: PermissionRule | None
    decision: PermissionDecision
    reason: str
    source: str
    reason_code: str
    reason_params: tuple[tuple[str, str], ...]
    executable: str = ""
    executable_target: str = ""
    command_rule: bool = False
    # Programs of a compound command that still need a rule, one per program.
    missing_command_rules: tuple[PermissionRule, ...] = ()
    # ``auto`` may have the reviewer answer this question instead of the user.
    reviewable: bool = False

class PermissionResolver:
    """Pure resource preparation and invocation authority construction."""

    def __init__(self, policy: PermissionPolicy | None = None, *, execution_mode: str = "sandbox", leaves_sandbox: bool = False):
        if execution_mode not in {"sandbox", "host"}:
            raise ValueError("execution_mode must be sandbox or host")
        self.execution_mode = execution_mode
        self.leaves_sandbox = leaves_sandbox
        self.policy = policy or PermissionPolicy()

    def prepare(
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
    ) -> PermissionResolution:
        arguments = dict(tool_call.arguments)
        if backend is not None:
            fixed_cwd = cwd or backend.cwd()
        elif cwd is not None:
            fixed_cwd = cwd
        else:
            return self._deny(
                arguments,
                "No fixed execution environment is available",
                source="resolver",
                reason_code="permission.no_environment",
            )

        try:
            access = subject.describe_access(arguments)
            if not isinstance(access, ToolAccess) or not access.operations:
                raise TypeError("describe_access must return ToolAccess with operations")
        except ValueError as exc:
            # What the call asks for cannot be done, which is no fault of the tool.
            return self._deny(arguments, str(exc), source="unusable_call")
        except Exception as exc:
            return self._deny(
                arguments,
                f"{subject.name}: access description failed: {type(exc).__name__}: {exc}",
                source="access_description_error",
            )

        if "shell" in access.operations and not scope.contains(fixed_cwd.value):
            return self._deny(arguments, "Authorize the working directory before running Shell", source="scope", reason_code="permission.outside_scope")
        try:
            _blocked_paths(backend, fixed_cwd, scope.blocked)
        except Exception as exc:
            return self._deny(arguments, f"Protected boundary could not be resolved: {exc}", source="protected_path", reason_code="permission.protected_path")
        resolved = self._resolve_targets(access.targets, backend, fixed_cwd, scope)
        if resolved is None:
            return self._deny(
                arguments,
                "The tool resource could not be resolved",
                source="resolver",
                reason_code="permission.unresolved_target",
            )
        forbidden = next(
            (item for item in resolved if item.classification == PathClass.FORBIDDEN),
            None,
        )
        if forbidden is not None:
            return self._deny(
                arguments,
                "The target is a protected permission file and cannot be accessed directly",
                reason_code="permission.protected_path",
                risk_flags=(*access.risk_flags, "protected_path"),
                source="protected_path",
            )

        # Reading needs any approved root; writing needs a writable one. A
        # read-only grant therefore never removes write access found elsewhere.
        in_scope = all(
            item.classification in {None, PathClass.IN_ORIGIN, PathClass.IN_GRANTED}
            and (item.path is None or item.declaration.operation != "file_write" or scope.can_write(item.path.value))
            for item in resolved
        )
        effective_access = access
        if any(item.path is not None and item.declaration.operation == "file_write" and is_git_control(item.path.value)
               for item in resolved) and GIT_CONTROL_FLAG not in access.risk_flags:
            effective_access = replace(effective_access, risk_flags=(*effective_access.risk_flags, GIT_CONTROL_FLAG))
        if not in_scope and "path_outside_scope" not in access.risk_flags:
            effective_access = replace(
                effective_access, risk_flags=(*effective_access.risk_flags, "path_outside_scope")
            )
        access_subject = access.subject or _subject_from_arguments(arguments)
        if effective_access.subject != access_subject:
            effective_access = replace(effective_access, subject=access_subject)
        sandbox_key = scope.shell_fingerprint(self.execution_mode)
        argv = direct_command_argv(access_subject, dialect=command_dialect(fixed_cwd.value)) if "shell" in access.operations else None
        resolve_executable = getattr(backend, "resolve_executable", None)
        executable = resolve_executable(argv[0], cwd=fixed_cwd) if argv and callable(resolve_executable) else None
        executable_target = backend.resolve_path(executable, cwd=fixed_cwd).value if executable else ""
        context = replace(_match_context(arguments, resolved, scope), cwd=fixed_cwd.value, sandbox_key=sandbox_key,
                          operations=tuple(sorted(access.operations)), executable=executable or "", executable_target=executable_target, execution_mode=self.execution_mode,
                          leaves_sandbox=self.leaves_sandbox and "shell" in access.operations)
        publication = getattr(subject, "publication", None) if "publish" in access.operations else None
        if publication is not None:
            context = replace(context, destination=publication.destination, own_destination=publication.own)
        if "user_browser" in access.operations:
            context = replace(context, site=site_of(context.url))
        ports = _listen_ports(access)
        context = replace(context, ports=tuple(map(str, ports)), hook_answer=getattr(subject, "hook_answer", ("", "")))
        if subject.name in {WEB_FETCH, BROWSER_OPEN}:
            context = replace(context, named_link=is_named_link(context.url, getattr(subject, "user_links", tuple)()))
        if subject.name == WEB_FETCH:
            context = replace(context, documentation=is_documentation(context.url))
        if access.operations <= _NETWORK:
            context = replace(context, local_service=self._local_service(context, subject),
                              package_registry=self._package_registry(context, subject))
        if not in_scope and access.operations == {"file_read"} and self.execution_mode == "sandbox":
            context = replace(context, open_read=_commands_read(resolved, backend))
        if "shell" in access.operations and self.execution_mode == "sandbox":
            context = replace(context, read_only=_reads_only(access_subject, backend, fixed_cwd, scope))
        if "shell" in access.operations:
            context = replace(context, beside_task=getattr(subject, "works_beside", bool)())
        all_rules = (*session_rules, *(self.policy.settings.allow if self.policy.settings else ()))
        missing_command_rules: tuple[PermissionRule, ...] = ()
        applied_rules = session_rules
        if "shell" in access.operations and argv is None:
            sandboxed = self.execution_mode == "sandbox"
            analyzed = command_segments(access_subject, dialect=command_dialect(fixed_cwd.value), sandboxed=sandboxed)
            segments: tuple[tuple[str, str, tuple[str, ...]], ...] = ()
            missing: list[tuple[str, str, tuple[str, ...]]] = []
            if analyzed:
                # Empty when a program does not exist yet: an earlier part of the line may
                # install it. No remembered program covers such a command.
                segments = _resolved_segments(access_subject, backend, fixed_cwd, sandboxed=sandboxed)
            if analyzed and segments:
                missing = [item for item, words in zip(segments, analyzed, strict=True) if not any(
                    rule.tool_name == subject.name and (rule.covers(item[0], item[1], item[2], self.execution_mode)
                                                        or _pattern_allows(rule, words, outside=self.leaves_sandbox))
                    for rule in all_rules)]
                if not missing:
                    # Deny and ask rules still run first; this only answers the allow step.
                    applied_rules = (*session_rules, PermissionRule(subject.name, kind="shell", pattern=access_subject, exact=True, cwd=fixed_cwd.value, sandbox_key=sandbox_key, execution_mode=self.execution_mode))
            missing_command_rules = tuple({item[0]: PermissionRule(
                subject.name, kind="command", argv=(item[0],), command_match="executable", cwd=fixed_cwd.value, sandbox_key=sandbox_key,
                execution_mode=self.execution_mode, operations=("shell",), executable_target=item[1]) for item in missing}.values())
        decision, reason, source, reason_code, reason_params = self.policy.apply(
            effective_access,
            tool_name=subject.name,
            subject=access_subject,
            in_scope=in_scope,
            context=context,
            session_rules=applied_rules,
            interaction_mode=interaction_mode,
            permission_mode=permission_mode,
        )

        remember_rule = _rememberable_rule(
            subject.name, arguments, effective_access, resolved, scope
        )
        if "shell" in effective_access.operations and not effective_access.operations & {"network_read", "network_write"}:
            remember_rule = PermissionRule(subject.name, kind="shell", pattern=access_subject, exact=True, cwd=fixed_cwd.value, sandbox_key=sandbox_key, execution_mode=self.execution_mode)

        if publication is not None:
            remember_rule = PermissionRule.publication_grant(subject.name, publication.destination)

        if subject.requires_user_interaction and decision != "deny":
            decision = "ask"
            if not reason:
                reason = "This action needs the user"
                reason_code = "permission.user_interaction"
                reason_params = {}
            source = "user_interaction"
        reviewable = decision == "ask" and not subject.requires_user_interaction and self.policy.reviewable(
            reason_code, tool_name=subject.name, subject=access_subject, context=context, permission_mode=permission_mode,
        )

        return PreparedPermission(arguments, effective_access, resolved, fixed_cwd, identity, scope, remember_rule, decision, reason, source, reason_code, _pairs(reason_params), executable or "", executable_target, any(rule.kind == "command" and rule.matches(subject.name, access_subject, context=context) for rule in all_rules), missing_command_rules, reviewable)

    def _local_service(self, context: MatchContext, subject: PermissionSubject) -> str:
        destination = network_destination(context)
        if destination is None or not is_loopback(destination[0]):
            return ""
        if destination[1] in getattr(subject, "served_ports", frozenset)():
            return "session"
        return "commands" if self.execution_mode == "sandbox" and getattr(subject, "commands_reach_local_servers", bool)() else ""

    def _package_registry(self, context: MatchContext, subject: PermissionSubject) -> bool:
        destination = network_destination(context)
        return (destination is not None and context.url.lower().startswith("https:") and is_package_registry(*destination[:2])
                and self.execution_mode == "sandbox" and getattr(subject, "commands_reach_registries", bool)())

    def _resolve_targets(
        self,
        targets: tuple[AccessTarget, ...],
        backend: PathResolver | None,
        cwd: ExecutionPath,
        scope: AccessScope,
    ) -> tuple[ResolvedTarget, ...] | None:
        result: list[ResolvedTarget] = []
        for target in targets:
            if target.kind in {"file", "directory"}:
                if backend is None:
                    return None
                try:
                    path = backend.resolve_path(target.value, cwd=cwd)
                except Exception:
                    return None
                result.append(ResolvedTarget(target, path, scope.classify(path.value, write=target.operation == "file_write")))
            else:
                result.append(ResolvedTarget(target, None, None))
        return tuple(result)


    def issue(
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
        changes: AuthorizationChange | None = None,
        network_enabled: bool = False,
        reason_code: str = "",
        reason_params: dict[str, str] | None = None,
        command_argv: tuple[str, ...] = (),
        executable_target: str = "",
        tool_name: str = "",
        session_rules: tuple[PermissionRule, ...] = (),
    ) -> PermissionResolution:
        allow_rules = (*session_rules, *(self.policy.settings.allow if self.policy.settings else ()))
        grant_targets = tuple(
            GrantTarget(item.path, item.declaration.operation, item.declaration.recursive)
            for item in targets
            if item.path is not None
        )
        grant = InvocationGrant(
            identity,
            cwd.environment_id,
            cwd,
            access.operations,
            grant_targets,
            access.subject,
            access.subject if "shell" in access.operations else None,
            _blocked_paths(backend, cwd, scope.blocked),
            tuple(backend.resolve_path(str(root), cwd=cwd) for root in scope.roots) if backend else (),
            tuple(backend.resolve_path(str(root), cwd=cwd) for root in scope.writable_roots) if backend else (),
            network_enabled,
            execution_mode=self.execution_mode,
            command_argv=command_argv,
            executable_target=executable_target,
            network_targets=tuple(NetworkTarget(str(item.declaration.value), item.declaration.http_method or "GET", item.declaration.operation,
                                                _private_allowed(str(item.declaration.value), allow_rules))
                                  for item in targets if item.declaration.kind == "url"),
            denied_rules=tuple(rule for rule in (self.policy.settings.deny if self.policy.settings else ())
                               if rule.kind in {"file", "directory"} and (rule.tool_name == "*" or names_tool(rule.tool_name, tool_name))),
            origin=str(scope.origin),
            project=str(scope.project_root or scope.origin),
            temporary=str(scope.temporary[0]) if scope.temporary else "",
            shell_files=tuple(ExecutionPath(cwd.environment_id, str(path)) for path in scope.files),
            open_read=reason_code == "permission.open_read",
            listen_ports=_listen_ports(access),
            shell_readonly=tuple(backend.resolve_path(str(root), cwd=cwd) for root in scope.extensions) if backend else (),
        )
        return PermissionResolution(
            arguments,
            "allow",
            reason,
            access.risk_flags,
            source,
            grant,
            changes or AuthorizationChange(),
            reason_code=reason_code,
            reason_params=_pairs(reason_params or {}),
        )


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


def _listen_ports(access: ToolAccess) -> tuple[int, ...]:
    return tuple(int(target.value) for target in access.targets if target.operation == "local_server")


def _private_allowed(url: str, rules: tuple[PermissionRule, ...]) -> bool:
    destination = network_destination(MatchContext(url=url))
    if destination is None:
        return False
    host, port, literal_private = destination
    if literal_private:
        return True
    context = MatchContext(network_host=host, network_port=port, network_private=True)
    return any(rule.is_host_rule and rule.allow_private and rule.matches(SHELL, host, context=context) for rule in rules)


def sandbox_network_granted(
    session_rules: tuple[PermissionRule, ...] = (),
    settings: PermissionSettings | PermissionConfiguration | None = None,
    *,
    execution_mode: str = "",
) -> bool:
    """True when a sandbox-network capability grant is on file for this execution mode."""
    if execution_mode != "sandbox":
        return False
    allow = settings.allow if settings is not None else ()
    return any(
        rule.kind == "sandbox_network" and rule.execution_mode == "sandbox"
        for rule in (*session_rules, *allow)
    )


GIT_CONTROL_FLAG = "writes_git_control"
_GIT_CONTROL_NAMES = frozenset({"config", "config.worktree", "hooks"})


def is_git_control(path: str) -> bool:
    """Whether writing ``path`` changes what Git executes (config, hooks, gitdir link)."""
    parts = [part.casefold() for part in path_module(path).normpath(path).replace("\\", "/").split("/")]
    for index, part in enumerate(parts):
        if part != ".git":
            continue
        rest = parts[index + 1:]
        if not rest or rest[0] in _GIT_CONTROL_NAMES or "hooks" in rest or rest[-1] == "config.worktree":
            return True
        # Submodule gitdirs live under .git/modules/<name>/ (names may hold
        # slashes); Git reads their config whenever it enters the submodule.
        if rest[0] == "modules" and rest[-1] == "config":
            return True
    return False


def _pairs(params: dict[str, str]) -> tuple[tuple[str, str], ...]:
    return tuple((key, str(value)) for key, value in params.items())


def _matches(rules, tool_name: str, subject: str, *, effect: str, context: MatchContext | None) -> bool:
    return any(
        rule.matches(tool_name, subject, effect=effect, context=context)
        for rule in rules
    )


def _matching(rules, tool_name: str, subject: str, *, effect: str, context: MatchContext | None) -> list[PermissionRule]:
    return [rule for rule in rules if rule.matches(tool_name, subject, effect=effect, context=context)]


def _rule_text(rule: PermissionRule) -> str:
    """How the user's file writes a command rule; "" for rules that cannot be Wright's stock ones."""
    if rule.kind != "shell" or rule.lifetime == "project":
        return ""
    return f"{rule.tool_name}({rule.subject_glob or rule.pattern})"


def _shown_rule(rule: PermissionRule) -> str:
    """A rule as the settings page and the user's file name it."""
    pattern = rule.subject_glob or " ".join(rule.argv) or rule.pattern
    return f"{rule.tool_name}({pattern})" if pattern and pattern != "*" else rule.tool_name


def _subject_from_arguments(arguments: dict) -> str:
    for key in ("command", "file", "directory", "path", "url"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            return value
    return json.dumps(arguments, ensure_ascii=False, sort_keys=True)


_UNREMEMBERED_OPERATIONS = frozenset({
    "shell",
    "local_server",
    "network_write",
    "external_unknown",
    "execution_control",
    "persistent_write",
})
_UNREMEMBERED_FLAGS = frozenset({
    GIT_CONTROL_FLAG,
    "executes_shell",
    "deletes_files",
    "modifies_git_state",
    "mutates_remote_state",
    "network_fetch",
    "package_manager",
})


def rememberable_access(access: ToolAccess) -> bool:
    """Whether an approval of this access may be saved as a resource grant."""
    return not (access.operations & _UNREMEMBERED_OPERATIONS or _UNREMEMBERED_FLAGS & set(access.risk_flags))


def _rememberable_rule(
    tool_name: str,
    arguments: dict,
    access: ToolAccess,
    resolved: tuple[ResolvedTarget, ...],
    scope: AccessScope,
) -> PermissionRule | None:
    """Return a bounded rule. The pattern is built from the canonical path."""

    if "user_browser" in access.operations:
        site = site_of(access.subject)
        return PermissionRule.website_grant(site) if site and "network_write" not in access.operations else None
    if tool_name == WEB_SEARCH and access.operations == frozenset({"network_read"}):
        return PermissionRule(tool_name, kind="tool", operations=("network_read",))
    if CHOSEN_PROVIDER in access.risk_flags:
        files = [item.path.value for item in resolved if item.path is not None]
        # A grant for a whole tool holds inside the session's folders only.
        return PermissionRule(tool_name, kind="tool") if all(_containing_root(path, scope) for path in files) else None
    if mcp_server_of(tool_name) and access.operations == frozenset({"external_unknown"}):
        return PermissionRule(tool_name, kind="tool")
    if not rememberable_access(access):
        return None

    file_targets = [
        item for item in resolved
        if item.path is not None and item.declaration.kind == "file"

    ]
    paths = {item.path.value for item in file_targets if item.path is not None}
    if len(paths) == 1:
        item = file_targets[0]
        assert item.path is not None
        root = _containing_root(item.path.value, scope) or item.path.parent.value
        relative = relative_to_root(item.path.value, root) if root else None
        if root and relative and ".." not in PurePosixPath(relative).parts:
            pattern = relative
            operations = tuple(sorted({
                target.declaration.operation for target in file_targets
            }))
            return replace(PermissionRule.file_grant("*", root, pattern, operations), exact=True)

    directory_targets = [item for item in resolved if item.path is not None and item.declaration.kind == "directory"]
    if len(directory_targets) == 1:
        item = directory_targets[0]
        return PermissionRule("*", kind="directory", root=item.path.value, operations=("file_read",), recursive=True)

    url_value = arguments.get("url")
    if isinstance(url_value, str) and url_value and "network_read" in access.operations:
        origin = parse_http_origin(url_value)
        method = str(arguments.get("method", "GET")).upper()
        if origin is not None and method in {"GET", "HEAD", "OPTIONS"}:
            scheme, host, port = origin
            return PermissionRule.network_grant(tool_name, scheme, host, port, (method,))
    return None


def _containing_root(path: str, scope: AccessScope) -> str | None:
    roots = [str(item) for item in scope.roots]
    containing = [root for root in roots if path == root or is_under(path, root)]
    if not containing:
        return None
    return max(containing, key=len)


def _match_context(
    arguments: dict,
    resolved: tuple[ResolvedTarget, ...],
    scope: AccessScope,
) -> MatchContext:
    files = tuple(
        (item.path.value, item.declaration.operation)
        for item in resolved
        if item.path is not None and item.declaration.kind in {"file", "directory"}
    )
    url = ""
    for item in resolved:
        if item.declaration.kind == "url" and isinstance(item.declaration.value, str):
            url = item.declaration.value
            break
    if not url:
        raw_url = arguments.get("url")
        url = raw_url if isinstance(raw_url, str) else ""
    method = next((item.declaration.http_method for item in resolved if item.declaration.http_method), arguments.get("method", "GET"))
    return MatchContext(
        session_origin=str(scope.origin),
        files=files,
        url=url,
        method=str(method).upper() if isinstance(method, str) else "GET",
        session_temp=bool(files and scope.temporary) and all(is_under(path, scope.temporary[0]) for path, _ in files),
    )


def _permission_shape(access: ToolAccess) -> tuple:
    return (
        access.operations,
        tuple((target.kind, target.operation, target.value, target.recursive, target.http_method) for target in access.targets),
        access.subject,
    )


def _reads_only(command: str, backend, cwd: ExecutionPath, scope: AccessScope) -> bool:
    """Every program is a known reader installed outside the session's directories.

    A program under the workspace or a granted directory could be anything that
    happens to share a reader's name, so it is not trusted by that name.
    """
    if command_segments(command, dialect=command_dialect(cwd.value)) == ():
        return True  # nothing but words the shell knows itself, such as echo and test

    def installed(*paths: str) -> bool:
        return all(scope.classify(path) == PathClass.OUTSIDE and not scope.can_write(path) for path in paths)

    segments = _resolved_segments(command, backend, cwd, sandboxed=True)
    if not segments or not all(read_only_program(target, args) and installed(executable, target) for executable, target, args in segments):
        return False
    if "timeout" not in command:
        return True
    timeout = backend.resolve_executable("timeout", cwd=cwd)
    return bool(timeout) and installed(timeout, backend.resolve_path(timeout, cwd=cwd).value)


def _resolved_segments(command: str, backend, cwd: ExecutionPath, *, sandboxed: bool) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """(executable, target, arguments) per program; empty when any is unknown."""
    segments = command_segments(command, dialect=command_dialect(cwd.value), sandboxed=sandboxed)
    resolve_executable = getattr(backend, "resolve_executable", None)
    if not segments or not callable(resolve_executable):
        return ()
    resolved = []
    for argv in segments:
        executable = resolve_executable(argv[0], cwd=cwd)
        if not executable:
            return ()
        resolved.append((executable, backend.resolve_path(executable, cwd=cwd).value, argv[1:]))
    return tuple(resolved)


def _blocked_paths(
    backend: PathResolver | None,
    cwd: ExecutionPath,
    protected: tuple[Path, ...],
) -> tuple[ExecutionPath, ...]:
    if backend is None:
        return ()
    paths: list[ExecutionPath] = []
    for forbidden in protected:
        path = backend.resolve_path(str(forbidden), cwd=cwd)
        if path not in paths:
            paths.append(path)
    return tuple(paths)
