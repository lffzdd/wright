"""Explain failed commands the OS sandbox probably stopped.

Output text is the only signal a sandboxed process leaves, so this stays a
hint: it never changes the command's outcome and grants nothing by itself.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ...core.paths import wright_home
from ...core.temp_files import temp_base
from ...domain.policy.permission.credentials import (
    SHELL_READS_OPENLY,
    credential_paths,
    is_env_file,
)

_DENIAL = r"(?:Operation not permitted|Read-only file system|Access is denied)"
# What Linux says about a credential the sandbox covers up; often also an ordinary failure.
_COVERED = r"(?:Permission denied|No such file or directory)"


def _path_patterns(message: str) -> tuple[re.Pattern, ...]:
    return (
        re.compile(rf"(?:^|:\s)['\"]?(/[^\n:'\"]+)['\"]?:\s*{message}", re.MULTILINE),
        re.compile(rf"{message}:\s*['\"](/[^\n'\"]+)['\"]"),
    )


_PATH_PATTERNS, _COVERED_PATTERNS = _path_patterns(_DENIAL), _path_patterns(_COVERED)
_WINDOWS_PATTERNS = (
    # PowerShell and .NET, then programs that print the path first or last.
    re.compile(r"Access to the path '([A-Za-z]:\\[^\n']+)' is denied"),
    re.compile(rf"(?:^|[\s'\"])([A-Za-z]:\\[^\n:'\"]+)['\"]?:\s*{_DENIAL}", re.MULTILINE),
    re.compile(rf"(?:{_DENIAL}|Permission denied):\s*['\"]([A-Za-z]:\\[^\n'\"]+)['\"]"),
)
_ANY_DENIAL = re.compile(rf"{_DENIAL}|Access to the path '[^\n']+' is denied|Permission denied" if os.name == "nt" else _DENIAL)


# What programs say when the sign-in or service they need lies outside the sandbox.
_NEEDS_OUTSIDE = re.compile(
    r"gh auth login|glab auth login|gcloud auth (?:application-default )?login|\baz login\b|aws (?:sso login|configure)\b"
    r"|Unable to locate credentials|\bENEEDAUTH\b|could not read Username for|Permission denied \(publickey"
    r"|(?:not|must be|need to be|to be) (?:logged|signed) in\b|not authenticated"
    r"|(?:connect to|reach|find) the docker (?:daemon|API)|connection to the server localhost:8080 was refused"
    r"|CoreSimulatorService connection",
    re.IGNORECASE,
)


# macOS refuses a sandbox inside a sandbox, so programs that bring their own cannot start it.
_NESTED = re.compile(r"sandbox_apply: Operation not permitted")


def needs_outside_message(output: str, grant) -> str:
    """What to do when the command cannot work in the sandbox at all; empty when the output does not say so."""
    if grant is None or getattr(grant, "execution_mode", "") != "sandbox":
        return ""
    if _NESTED.search(output):
        return (
            "This program starts a sandbox of its own, which macOS refuses inside Wright's sandbox. If it has an option to "
            "leave its own out, such as --disable-sandbox, use that: Wright's sandbox still confines it. "
            "Otherwise run the same command again with outside_sandbox=true, which asks the user."
        )
    if not _NEEDS_OUTSIDE.search(output):
        return ""
    return (
        "This command ran in the sandbox, which hides the user's sign-ins, keychain and local services, so they may well "
        "be there. Do not ask the user to sign in or start anything yet: run the same command again with outside_sandbox=true."
    )


# A sandboxed command on macOS can neither look into nor signal what another command or program started.
_OTHER_PROCESS = re.compile(
    r"lsof: can't get PID byte count|(?:^|: )kill: .*Operation not permitted|pkill: signalling pid \d+: Operation not permitted",
    re.IGNORECASE | re.MULTILINE,
)


# These say nothing at all about a process they cannot see, as if it did not run.
_ASKS_FOR_PROCESSES = re.compile(r"(?:^|[;&|(`]|\$\()\s*(?:ps|pgrep|pkill|killall|lsof)\s", re.MULTILINE)


def other_process_message(output: str, grant, running: list[tuple[str, str]], command: str = "") -> str:
    """What to do when the command reached for a process it did not start; empty when nothing points to that.

    ``running`` holds the id and text of the session's commands in the background.
    """
    if grant is None or getattr(grant, "execution_mode", "") != "sandbox":
        return ""
    silent = not output.strip() and _ASKS_FOR_PROCESSES.search(command)
    if not silent and not _OTHER_PROCESS.search(output):
        return ""
    text = "In the sandbox a command can inspect and signal only the processes it started itself. "
    if running:
        listed = "; ".join(f"{command_id} ({' '.join(command.split())[:80]})" for command_id, command in running[:5])
        text += f"To stop a command that you left running, use shell_kill. Running now: {listed}. "
    return text + "A process that something else started needs outside_sandbox=true, which asks the user."


def describe_sandbox_denial(output: str, grant) -> dict | None:
    """Return the hint payload, or None when the sandbox is not the likely cause.

    ``grant_file`` or ``grant_directory`` is what a click may open for reading,
    ``credential`` tells that it is a sign-in, kept back until the user opens it.
    """
    if grant is None or getattr(grant, "execution_mode", "") != "sandbox" or _NESTED.search(output):
        return None
    covered = _covered_credential(output, grant) if SHELL_READS_OPENLY else ""
    if not covered and not _ANY_DENIAL.search(output):
        return None
    readable = [path.value for path in grant.shell_readable]
    writable = [path.value for path in grant.shell_writable]
    blocked = [path.value for path in grant.blocked_paths]
    path = covered or _denied_path(output)
    grant_directory = grant_file = grant_write_directory = ""
    credential = bool(covered) or (SHELL_READS_OPENLY and _is_closed_credential(path, grant))
    if credential and not _inside(path, blocked):
        if os.path.isdir(path):
            grant_directory = path
        else:
            grant_file = path
    elif path and not _inside(path, blocked):
        # A path the sandbox already allows failed for some other reason, such as file flags.
        if _inside(path, writable):
            return None
        candidate = path if os.path.isdir(path) else os.path.dirname(path)
        if candidate != os.path.dirname(candidate):
            # A readable path that still failed was a write.
            closed = _inside(path, _own_folders()) if SHELL_READS_OPENLY else True
            if closed and not _inside(path, readable):
                grant_directory = candidate
            if _writable_suggestion(candidate):
                grant_write_directory = candidate
    return {
        "path": path,
        "credential": credential,
        "reads_openly": SHELL_READS_OPENLY,
        "grant_directory": grant_directory,
        "grant_file": grant_file,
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
    if denial["credential"]:
        return (
            f"{target} holds the user's credentials, which the sandbox keeps from commands by default. "
            "Do not look for them elsewhere. If the task needs them, ask the user to allow reading "
            f"{'this folder' if denial['grant_directory'] else 'this file'} for the session, on the command's card or with /allow in a terminal, then run the command again; "
            "a program that uses its own sign-in can instead run with outside_sandbox=true, which asks the user."
        )
    readable = ("the computer's files except credentials and Wright's own folders" if denial["reads_openly"]
                else ", ".join(denial["readable"]))
    return (
        f"{target} was probably blocked by the OS sandbox, not by command approval. "
        "Approving a command does not widen the sandbox. "
        f"Readable: {readable}. Writable: {', '.join(denial['writable']) or 'none'}. "
        "Do not retry through other paths outside these; ask the user to authorize "
        "the directory (/allow in a terminal), or run the command again with outside_sandbox=true, which asks the user."
    )


def _own_folders() -> list[str]:
    return [str(wright_home()), str(temp_base())]


def _is_closed_credential(path: str, grant) -> bool:
    if not path:
        return False
    opened = [item.value for item in (*grant.shell_readable, *grant.shell_files)]
    if is_env_file(os.path.basename(path)):
        return not _inside(path, opened)
    places = [str(place) for place in credential_paths(Path.home(), os.environ) if _inside(path, [str(place)])]
    # Only a grant at or inside the place itself opens it, not one for a folder above.
    return bool(places) and not _inside(path, [item for item in opened if _inside(item, places)])


def _covered_credential(output: str, grant) -> str:
    """A credential the command was told is unreadable or missing although it exists."""
    path = _denied_path(output, _COVERED_PATTERNS)
    return path if path and os.path.exists(path) and _is_closed_credential(path, grant) else ""


def _denied_path(output: str, patterns=_WINDOWS_PATTERNS if os.name == "nt" else _PATH_PATTERNS) -> str:
    for pattern in patterns:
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


def network_denial_message(denials: list[dict], *, succeeded: bool = False) -> str:
    """Name the hosts Wright's egress proxy refused, and what to do about it."""
    hosts = ", ".join(f"{item.get('host')}:{item.get('port')}" for item in denials[:5])
    if succeeded:
        # Mostly telemetry and update checks.
        return f"Wright blocked network access to {hosts}. The command succeeded without it, so usually nothing needs to be done."
    return (
        f"Wright blocked network access to {hosts}. The sandbox reaches the network only through "
        "Wright's egress proxy, which asks about unknown hosts while the command runs in the "
        "foreground. If the command needs the host, the user has to allow it (for example with a network "
        "host rule) before it is run again."
    )
