"""Explain failed commands the OS sandbox probably stopped.

Output text is the only signal a sandboxed process leaves, so this stays a
hint: it never changes the command's outcome and grants nothing by itself.
"""

from __future__ import annotations

import os
import re

_DENIAL = r"(?:Operation not permitted|Read-only file system|Access is denied)"
_PATH_PATTERNS = (
    re.compile(rf"(?:^|:\s)['\"]?(/[^\n:'\"]+)['\"]?:\s*{_DENIAL}", re.MULTILINE),
    re.compile(rf"{_DENIAL}:\s*['\"](/[^\n'\"]+)['\"]"),
)
_WINDOWS_PATTERNS = (
    # PowerShell and .NET, then programs that print the path first or last.
    re.compile(r"Access to the path '([A-Za-z]:\\[^\n']+)' is denied"),
    re.compile(rf"(?:^|[\s'\"])([A-Za-z]:\\[^\n:'\"]+)['\"]?:\s*{_DENIAL}", re.MULTILINE),
    re.compile(rf"(?:{_DENIAL}|Permission denied):\s*['\"]([A-Za-z]:\\[^\n'\"]+)['\"]"),
)
_ANY_DENIAL = re.compile(rf"{_DENIAL}|Access to the path '[^\n']+' is denied|Permission denied" if os.name == "nt" else _DENIAL)


def describe_sandbox_denial(output: str, grant) -> dict | None:
    """Return the hint payload, or None when the sandbox is not the likely cause."""
    if grant is None or getattr(grant, "execution_mode", "") != "sandbox":
        return None
    if not _ANY_DENIAL.search(output):
        return None
    readable = [path.value for path in grant.shell_readable]
    writable = [path.value for path in grant.shell_writable]
    blocked = [path.value for path in grant.blocked_paths]
    path = _denied_path(output)
    grant_directory = grant_write_directory = ""
    if path and not _inside(path, blocked):
        # A path the sandbox already allows failed for some other reason, such as file flags.
        if _inside(path, writable):
            return None
        candidate = path if os.path.isdir(path) else os.path.dirname(path)
        if candidate != os.path.dirname(candidate):
            # A readable path that still failed was a write.
            if not _inside(path, readable):
                grant_directory = candidate
            if _writable_suggestion(candidate):
                grant_write_directory = candidate
    return {
        "path": path,
        "grant_directory": grant_directory,
        "grant_write_directory": grant_write_directory,
        "readable": readable,
        "writable": writable,
    }


def _writable_suggestion(directory: str) -> bool:
    """A one-click write grant never covers a top-level directory or the home directory."""
    if len([part for part in os.path.splitdrive(directory)[1].split(os.sep) if part]) < 2:
        return False
    home = os.path.realpath(os.path.expanduser("~"))
    return not _inside(home, [directory])


def sandbox_denial_message(denial: dict) -> str:
    target = denial["path"] or "A path this command used"
    return (
        f"{target} was probably blocked by the OS sandbox, not by command approval. "
        "Approving a command does not widen the sandbox. "
        f"Readable: {', '.join(denial['readable'])}. Writable: {', '.join(denial['writable']) or 'none'}. "
        "Do not retry through other paths outside these directories; ask the user to authorize "
        "the directory or switch this session to host mode."
    )


def _denied_path(output: str) -> str:
    for pattern in _WINDOWS_PATTERNS if os.name == "nt" else _PATH_PATTERNS:
        match = pattern.search(output)
        if match:
            path = match.group(1).strip()
            # Python prints a path as a literal, with its backslashes doubled.
            return os.path.realpath(path.replace("\\\\", "\\") if os.name == "nt" else path)
    return ""


def _inside(path: str, roots: list[str]) -> bool:
    path = os.path.normcase(path)
    return any(path == root or path.startswith(root.rstrip(os.sep) + os.sep)
               for root in (os.path.normcase(os.path.realpath(item)) for item in roots))


def network_denial_message(denials: list[dict]) -> str:
    """Name the hosts Wright's egress proxy refused, and how to allow one."""
    hosts = ", ".join(f"{item.get('host')}:{item.get('port')}" for item in denials[:5])
    return (
        f"Wright blocked network access to {hosts}. The sandbox reaches the network only through "
        "Wright's egress proxy, which asks about unknown hosts while the command runs in the "
        "foreground. Allow the host (for example with a network host rule) and run the command again."
    )
