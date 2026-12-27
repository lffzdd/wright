"""The tool through which a code review hands in its findings, so that they can be shown at their lines."""

from __future__ import annotations

from typing import Any

from ...domain.model.tool import AccessTarget, ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import REPORT_FINDINGS
from ...domain.model.tool_runtime import ToolRuntime
from .file.common import _read_text, _relative_file, _safe_path

SEVERITIES = ("high", "medium", "low")
MAX_FINDINGS = 30
_MAX_ANCHOR_CHARS = 400


def report_findings(findings: list[dict[str, Any]], runtime: ToolRuntime) -> ToolResult:
    lines_of: dict[str, tuple[str, list[str] | None]] = {}
    shown, unplaced = [], []
    for index, finding in enumerate(findings, 1):
        asked = finding["path"]
        if asked not in lines_of:
            lines_of[asked] = _lines(asked, runtime)
        path, lines = lines_of[asked]
        line = finding.get("line")
        text = lines[line - 1].strip() if lines and line and line <= len(lines) else ""
        if line and not text:
            unplaced.append(f"{asked}:{line}")
        shown.append({
            "id": str(index), "path": path, "line": line if text else None,
            # The page finds the line again by its text once the file has changed.
            "code": text[:_MAX_ANCHOR_CHARS],
            "severity": finding["severity"],
            "title": " ".join(finding["title"].split()), "body": finding["body"].strip(),
        })
    shown.sort(key=lambda item: SEVERITIES.index(item["severity"]))
    note = "The review found nothing." if not shown else f"The user sees {len(shown)} finding(s) at their lines, and can have them fixed."
    if unplaced:
        note += f" Not a line with code, so shown for the whole file: {', '.join(unplaced)}."
    return ToolResult.success({"note": note}, display={"findings": shown})


def _lines(asked: str, runtime: ToolRuntime) -> tuple[str, list[str] | None]:
    """The path as the list of changes names it, and the lines of the file; none for one that was deleted."""
    try:
        path = _safe_path(asked, runtime)
        name = _relative_file(path, runtime)
    except (OSError, ValueError):
        return asked, None
    try:
        return name, _read_text(path, runtime, replace=True)[0].splitlines()
    except (OSError, ValueError):
        return name, None


def _describe(arguments: dict[str, Any]) -> ToolAccess:
    findings = arguments.get("findings")
    paths = dict.fromkeys(
        item["path"] for item in (findings if isinstance(findings, list) else ())
        if isinstance(item, dict) and isinstance(item.get("path"), str) and item["path"]
    )
    if not paths:
        return ToolAccess.internal_read(reason="show the findings of a review")
    return ToolAccess(
        frozenset({"file_read"}),
        tuple(AccessTarget("file", path, "file_read", False, "file") for path in paths),
        subject=next(iter(paths)), risk_flags=("reads_files",), reason="show the findings of a review at their lines",
    )


report_findings_tool = Tool(
    name=REPORT_FINDINGS,
    description=(
        "Show the findings of a finished code review at their lines in the user's list of changes. "
        "Call it once, after checking the findings, with all of them; an empty list says that the review found nothing. "
        "A later call replaces the earlier findings. Do not use it for anything but a review."
    ),
    parameters={
        "type": "object",
        "properties": {
            "findings": {
                "type": "array",
                "maxItems": MAX_FINDINGS,
                "items": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "minLength": 1, "description": "The file, relative to the working directory"},
                        "line": {
                            "type": "integer", "minimum": 1,
                            "description": "The line of the file as it is now that shows the problem best. For removed code, the line next to it. "
                                           "Leave it out when no line fits",
                        },
                        "severity": {"type": "string", "enum": list(SEVERITIES)},
                        "title": {"type": "string", "minLength": 1, "maxLength": 200, "description": "What goes wrong, in one short sentence"},
                        "body": {
                            "type": "string", "minLength": 1, "maxLength": 4_000,
                            "description": "The case that triggers it, why, and a short fix, in one paragraph of Markdown",
                        },
                    },
                    "required": ["path", "severity", "title", "body"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["findings"],
        "additionalProperties": False,
    },
    call=lambda arguments, runtime: report_findings(arguments["findings"], runtime),
    access_descriptor=_describe,
    required_capabilities=frozenset({"execution"}),
    # Only a review needs it, and the review skill says how to call it.
    defer_to_model=True,
)


__all__ = ["report_findings_tool"]
