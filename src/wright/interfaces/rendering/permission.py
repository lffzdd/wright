"""How an approval request reads in the terminal, for the fullscreen dialog and the plain console."""

from __future__ import annotations

from typing import Any

from ..i18n import present, t
from .publication import publication_lines


def choice_text(choice: dict[str, Any]) -> tuple[str, str, str]:
    """Label, scope and lifetime of one answer, in the interface language."""
    choice_id = str(choice.get("id") or "")
    label = present(f"permission.choice.{choice_id}", fallback=str(choice.get("label") or choice_id))
    scope_code = {"allow_once": "permission.scope.once", "deny": "permission.scope.none"}.get(choice_id, "")
    scope = present(scope_code, fallback=str(choice.get("scope") or ""))
    lifetime = present(f"permission.lifetime.{choice.get('lifetime', 'once')}", fallback=str(choice.get("persistence") or ""))
    return label, scope, lifetime


def shell_note_code(prompt: dict[str, Any]) -> str:
    """Which sentence tells what an approved command can reach."""
    if prompt.get("execution_mode") == "host":
        return "permission.host_shell_note"
    return "permission.shell_note_open" if prompt.get("sandbox_reads_openly") else "permission.shell_note"


def request_rows(payload: dict[str, Any]) -> list[tuple[str, str]]:
    """Name and value of everything there is to know before answering.

    What is about to happen comes first, because a small window cuts the end off.
    """
    text = {key: str(value) for key, value in payload.items() if isinstance(value, str)}
    subject, command, cwd = text.get("subject", ""), text.get("command", ""), text.get("cwd", "")
    boundary = text.get("shell_note", "")
    if boundary:
        boundary = present(shell_note_code(payload), {"cwd": cwd}, fallback=boundary)
    targets = "; ".join(str(target) for target in payload.get("targets") or ())
    publication = payload.get("publication")
    preview = publication_lines(publication) if publication else text.get("preview", "")
    rows = [
        ("permission.subject", subject if subject != command else ""),
        ("permission.command", command),
        ("tui.permission.http", f"{text.get('http_method', '')} {text.get('http_target', '')}".strip()),
        ("permission.preview", preview),
        ("permission.directory", cwd),
        ("permission.reason", present(text.get("reason_code", ""), payload.get("reason_params") or {}, fallback=text.get("reason", ""))),
        ("permission.grant", present(text.get("summary_code", ""), payload.get("summary_params") or {}, fallback=text.get("grant_summary", ""))),
        ("permission.boundary", boundary),
        ("permission.risk", ", ".join(str(flag) for flag in payload.get("risk_flags") or ())),
        ("permission.operation", text.get("operation", "")),
        ("permission.resources", targets if targets not in {subject, command} else ""),
        ("permission.principal", text.get("principal", "")),
    ]
    return [(t(name), value) for name, value in rows if value]


__all__ = ["choice_text", "request_rows"]
