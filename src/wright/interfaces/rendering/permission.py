"""How an approval request reads in the terminal, for the fullscreen dialog and the plain console."""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from typing import Any

from rich.text import Text

from ..i18n import present, t
from .diff import diff_text, without_file_names
from .publication import publication_lines


def choice_text(choice: dict[str, Any]) -> tuple[str, str, str]:
    """Label, scope and lifetime of one answer, in the interface language."""
    choice_id = str(choice.get("id") or "")
    label = present(f"permission.choice.{choice_id}", fallback=str(choice.get("label") or choice_id))
    scope_code = {"allow_once": "permission.scope.once", "deny": "permission.scope.none"}.get(choice_id, "")
    scope = _program_scope(choice) or present(scope_code, fallback=str(choice.get("scope") or ""))
    lifetime = present(f"permission.lifetime.{choice.get('lifetime', 'once')}", fallback=str(choice.get("persistence") or ""))
    return label, scope, lifetime


def choice_detail(choice: dict[str, Any]) -> str:
    """The exact program or address a rule is bound to; for other answers their sentence says it all."""
    if choice.get("resource_kind") in {"file", "directory", "sandbox_network", "invocation"}:
        return ""
    return choice_text(choice)[1]


def _program_scope(choice: dict[str, Any]) -> str:
    """The exact program a rule is bound to, and what it covers besides."""
    resource = choice.get("resource") or {}
    if choice.get("resource_kind") != "command" or not resource.get("argv") or resource.get("programs"):
        return ""
    match = "prefix" if resource.get("command_match") == "argv_prefix" else "program"
    place = "host" if resource.get("execution_mode") == "host" else "sandbox"
    return t(
        "permission.scope.command", command=shlex.join(str(part) for part in resource["argv"]),
        match=t(f"permission.scope.command.{match}"), place=t(f"permission.scope.command.{place}"),
    )


def answer_text(choice: dict[str, Any], cwd: str = "") -> str:
    """One answer as a sentence: what it allows, and for how long."""
    resource = choice.get("resource") or {}
    kind, scope = choice.get("resource_kind"), str(choice.get("scope") or "")
    if _all_edits(choice) and choice.get("lifetime") in {"session", "project"}:
        return t(f"terminal.answer.all_edits.{choice['lifetime']}")
    name, values = "", {}
    if kind == "command":
        argv = [str(part) for part in resource.get("argv") or ()]
        programs = [_program(str(path)) for path in resource.get("programs") or argv[:1]]
        if resource.get("command_match") == "argv_prefix":
            name, values = "prefix", {"prefix": " ".join([*programs, *argv[1:]])}
        elif programs:
            name, values = "program", {"program": ", ".join(programs)}
    elif kind == "shell":
        name = "command"
    elif kind in {"file", "directory"}:
        writes = "file_write" in (choice.get("operations") or ())
        name, values = f"{kind}_{'write' if writes else 'read'}", {"path": _shown_path(scope, cwd, kind == "directory")}
    elif kind == "sandbox_network":
        name = "sandbox_network"
    elif kind in {"network", "network_host"} and scope:
        name, values = "network", {"target": scope}
    elif kind == "website":
        name, values = "website", {"target": scope}
    elif kind == "tool" and resource.get("tool_name"):
        tool = str(resource["tool_name"])
        server = re.fullmatch(r"mcp__(.+)__\*", tool)
        name, values = ("mcp_server", {"server": server[1]}) if server else ("tool", {"tool": tool})
    lifetime = choice.get("lifetime")
    if not name or lifetime not in {"session", "project", "user"}:
        return choice_text(choice)[0]
    return t(f"terminal.answer.{name}", when=t(f"terminal.answer.when.{lifetime}"), **values)


def _all_edits(choice: dict[str, Any]) -> bool:
    return bool(choice.get("whole_project")) and "file_write" in (choice.get("operations") or ())


def _program(path: str) -> str:
    return re.sub(r"\.exe$", "", re.split(r"[\\/]", path)[-1] or path, flags=re.IGNORECASE)


def _shown_path(path: str, cwd: str, folder: bool) -> str:
    base = cwd.rstrip("\\/")
    separator = "\\" if "\\" in path and "/" not in path else "/"
    if base and path == base:
        path = "."
    elif base and path.startswith(base + separator):
        path = path[len(base) + 1:]
    return path.rstrip(separator) + separator if folder else path


_ANSWERS_ONCE = ("allow_once", "allow_once_network", "allow_once_batch")
_NETWORK_REASONS = frozenset({"permission.network_requested"})
_NETWORK_COMMAND = re.compile(
    r"(^|[\s;&|(])(git\s+(clone|fetch|pull|push|ls-remote|submodule)|ssh|scp|sftp|rsync|ping|nc|telnet|ftp|gh)\b")


def arrange_choices(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The answers worth showing at once, and the others for "More options".

    At once: this call, the most useful rule for the conversation, the same rule
    for the project, and no. The web console suggests the same rule
    (``quickChoice`` in approvalChoices.ts).
    """
    choices = list(payload.get("choices") or ())
    by_id = {str(choice.get("id")): choice for choice in choices}
    wants_network = payload.get("reason_code") in _NETWORK_REASONS
    shown = ["allow_once", "allow_once_batch"]
    if not wants_network and _may_need_network(payload):
        shown.append("allow_once_network")
    quick = _quick_choice([
        choice for ident, choice in by_id.items() if ident not in {*_ANSWERS_ONCE, "deny"} and choice.get("lifetime") == "session"
    ], payload, wants_network)
    if quick is not None:
        shown += [str(quick["id"]), str(quick["id"]).replace("allow_session_", "allow_project_", 1)]
    shown.append("deny")
    main = [by_id[ident] for ident in dict.fromkeys(shown) if ident in by_id]
    more = [choice for choice in choices if choice not in main]
    if len(more) == 1:  # it takes the row that "More options" would
        return [choice for choice in choices if choice in main or choice in more], []
    return main, more


def _quick_choice(rules: Sequence[dict[str, Any]], payload: dict[str, Any], network: bool) -> dict[str, Any] | None:
    def first(kind: str, *, writes: bool | None = None, **resource: str) -> dict[str, Any] | None:
        return next((
            rule for rule in rules if rule.get("resource_kind") == kind
            and (writes is None or writes == ("file_write" in (rule.get("operations") or ())))
            and all((rule.get("resource") or {}).get(key) == value for key, value in resource.items())
        ), None)

    if network and (rule := first("sandbox_network")):
        return rule
    outside = "path_outside_scope" in (payload.get("risk_flags") or ()) or payload.get("reason_code") == "permission.outside_scope"
    origin = next((
        rule for rule in rules
        if rule.get("resource_kind") == "network" and (rule.get("resource") or {}).get("path_match") != "exact"
    ), None)
    # One folder at a time would ask again for the next one, so edits are offered for the project.
    project = next((rule for rule in rules if _all_edits(rule)), None)
    folder = None if outside else project or first("directory", writes=True) or first("directory")
    return (
        first("network_host") or first("command", command_match="argv_prefix") or first("command", command_match="executable")
        or origin or folder or first("file", writes=False) or first("file") or next(iter(rules), None)
    )


def _may_need_network(payload: dict[str, Any]) -> bool:
    flags = set(payload.get("risk_flags") or ())
    return bool(flags & {"network_fetch", "package_manager"} or _NETWORK_COMMAND.search(str(payload.get("command") or "")))


def boundary_text(prompt: dict[str, Any]) -> str:
    """Where the command runs and what it can reach."""
    folder = t("permission.project_folder") if prompt.get("in_project_root") else str(prompt.get("cwd") or "")
    return present(shell_note_code(prompt), {"cwd": folder}, fallback=str(prompt.get("shell_note") or ""))


def shell_note_code(prompt: dict[str, Any]) -> str:
    """Which sentence tells what an approved command can reach."""
    if prompt.get("execution_mode") == "host":
        return "permission.host_shell_note"
    return "permission.shell_note_open" if prompt.get("sandbox_reads_openly") else "permission.shell_note"


# That it needs an answer is plain from being asked. The web console leaves out the same ones.
_GENERIC_REASONS = frozenset({"permission.needs_approval", "permission.publish"})

# Lines of a command that may fill a small window on their own.
_LONG_COMMAND = 10
# What the request itself does not show. A flag without a text only repeats it.
_RISKS = frozenset({
    "recursive_delete", "deletes_files", "may_delete_files", "modifies_git_state", "may_modify_git", "writes_git_control",
    "package_manager", "private_network", "protected_path", "path_outside_scope",
})


def private_memory_text(payload: dict[str, Any]) -> str:
    """What the call would send out of memory, as a sentence; empty for most calls."""
    found = payload.get("private_memory")
    return present(str(found.get("code") or ""), found.get("params") or {}) if isinstance(found, dict) else ""


def request_rows(payload: dict[str, Any], *, from_top: bool = False) -> list[tuple[str, str | Text]]:
    """Name and value of what helps to answer; the answers themselves say what they allow.

    What is about to happen comes first, because a small window cuts the end off.
    ``from_top`` is for a window that opens at the first row: printed text ends at the last one.
    """
    text = {key: str(value) for key, value in payload.items() if isinstance(value, str)}
    subject, command, cwd = text.get("subject", ""), text.get("command", ""), text.get("cwd", "")
    boundary = text.get("shell_note", "")
    if text.get("reason_code") == "permission.outside_sandbox":
        boundary = ""  # the reason says it
    elif boundary:
        boundary = boundary_text(payload)
    # This one repeats the target and the first answer.
    once = text.get("summary_code") == "permission.scope.invocation_only"
    grant = "" if once else present(
        text.get("summary_code", ""), payload.get("summary_params") or {}, fallback=text.get("grant_summary", ""))
    risks = [flag for flag in dict.fromkeys(payload.get("risk_flags") or ()) if flag in _RISKS]
    targets = "; ".join(str(target) for target in payload.get("targets") or ())
    publication = payload.get("publication")
    preview = publication_lines(publication) if publication else text.get("preview", "")
    proposed = payload.get("change")
    change = diff_text(without_file_names(str(proposed.get("diff") or ""))) if isinstance(proposed, dict) else Text()
    change.rstrip()
    reason = "" if text.get("reason_code") in _GENERIC_REASONS else present(
        text.get("reason_code", ""), payload.get("reason_params") or {}, fallback=text.get("reason", ""))
    long = from_top and command.count("\n") >= _LONG_COMMAND
    rows = [
        ("permission.reason", private_memory_text(payload)),
        ("permission.subject", subject if subject != command else ""),
        # Below a long script it would be out of sight.
        ("permission.reason", reason if long else ""),
        ("permission.command_note", text.get("command_note", "")),
        ("permission.command", command),
        ("tui.permission.http", f"{text.get('http_method', '')} {text.get('http_target', '')}".strip()),
        ("permission.preview", preview),
        ("permission.change", change),
        ("permission.directory", "" if boundary or payload.get("in_project_root") else cwd),
        ("permission.reason", "" if long else reason),
        ("permission.grant", grant),
        ("permission.boundary", boundary),
        ("permission.risk", ", ".join(t(f"terminal.risk.{flag}") for flag in risks)),
        ("permission.resources", targets if _shown_path(targets, cwd, False) not in {subject, command} and targets != subject else ""),
    ]
    return [(t(name), value) for name, value in rows if value]


__all__ = ["answer_text", "arrange_choices", "boundary_text", "choice_text", "private_memory_text", "request_rows"]
