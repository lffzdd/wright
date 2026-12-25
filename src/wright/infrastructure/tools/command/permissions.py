"""Command security checks, risk-flag classification, and access descriptors."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from ....domain.model.tool import AccessTarget, ToolAccess

_READ_ONLY_COMMANDS = {
    "cat",
    "cut",
    "diff",
    "du",
    "echo",
    "grep",
    "head",
    "ls",
    "pwd",
    "rg",
    "stat",
    "tail",
    "tree",
    "uname",
    "uniq",
    "wc",
    "which",
}
_READ_ONLY_GIT_SUBCOMMANDS = {
    "diff",
    "log",
    "show",
    "status",
    "rev-parse",
    "ls-files",
}


def is_execute_command_concurrency_safe(args: dict) -> bool:
    """保守识别只读 shell；解析不清、会改 cwd 或可能写入时一律排他。"""
    command = str(args.get("command", "")).strip()
    if not command or _has_output_redirection(command):
        return False
    if "$(" in command or "`" in command or "<(" in command or ">(" in command:
        return False
    if re.search(r"(^|[;&|]\s*)cd(?:\s|$)", command):
        return False

    tokens = _shell_tokens(command)
    names = _command_names(tokens)
    if not names:
        return False
    if "git" in names:
        try:
            git_index = next(
                i for i, token in enumerate(tokens) if Path(token).name == "git"
            )
            subcommand = tokens[git_index + 1]
        except (StopIteration, IndexError):
            return False
        if subcommand not in _READ_ONLY_GIT_SUBCOMMANDS:
            return False
        names.remove("git")

    return names <= _READ_ONLY_COMMANDS


MAX_PORTS = 8


def listen_ports(args: dict) -> tuple[int, ...]:
    ports = args.get("ports") or []
    if not isinstance(ports, list) or any(isinstance(port, bool) or not isinstance(port, int) for port in ports):
        raise ValueError("ports must be a list of port numbers")
    if len(ports) > MAX_PORTS or any(not 1024 <= port <= 65535 for port in ports):
        raise ValueError(f"ports takes up to {MAX_PORTS} numbers between 1024 and 65535")
    return tuple(dict.fromkeys(ports))


def describe_execute_command_access(args: dict) -> ToolAccess:
    command = str(args.get("command", ""))
    ports = listen_ports(args)
    risk_flags = (
        "executes_shell",
        *_command_risk_flags(command),
    )
    return ToolAccess(
        frozenset({
            "shell",
            *(("network_write",) if args.get("network") is True else ()),
            *(("local_server",) if ports else ()),
        }),
        (AccessTarget("command", command, "shell", kind="command"),
         *(AccessTarget("ports", str(port), "local_server") for port in ports)),
        subject=command,
        risk_flags=tuple(dict.fromkeys(risk_flags)),
        reason=_format_reason(
            "shell",
            "requires user approval by command tool policy",
            tuple(dict.fromkeys(risk_flags)),
        ),
    )


def _command_risk_flags(command: str) -> tuple[str, ...]:
    flags: list[str] = []
    tokens = _shell_tokens(command)
    command_names = _command_names(tokens)

    if {"rm", "rmdir", "unlink", "remove-item", "del", "erase"} & command_names:
        flags.append("deletes_files")
    if {"mv", "move-item", "move"} & command_names:
        flags.append("moves_files")
    if _has_output_redirection(command):
        flags.append("writes_via_redirection")
    if _has_git_state_change(tokens):
        flags.append("modifies_git_state")
    if {"curl", "wget"} & command_names:
        flags.append("network_fetch")
    if _changes_packages(tokens):
        flags.append("package_manager")

    return tuple(flags)


def _shell_tokens(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _command_names(tokens: list[str]) -> set[str]:
    names: set[str] = set()
    separators = {"&&", "||", ";", "|", "(", ")"}
    expect_command = True

    for token in tokens:
        if token in separators:
            expect_command = True
            continue
        if "=" in token and not token.startswith(("-", "./", "/")) and expect_command:
            continue
        if expect_command:
            names.add(Path(token).name.lower().removesuffix(".exe"))
            expect_command = False

    return names


def _has_output_redirection(command: str) -> bool:
    # Discarding output or joining streams writes nothing a person would need to review.
    remaining = re.sub(r"(?:&|\d)?>>?\s*/dev/null(?=$|[\s;&|)])|\d?>&\d(?=$|[\s;&|)])", " ", command)
    return bool(re.search(r"(^|[^<>])(?:>>?|[12]>>?|&>)\s*\S+", remaining))


def _has_git_state_change(tokens: list[str]) -> bool:
    state_changing = {
        "add",
        "commit",
        "reset",
        "checkout",
        "clean",
        "rebase",
        "merge",
        "push",
    }

    for idx, token in enumerate(tokens[:-1]):
        if Path(token).name == "git" and tokens[idx + 1] in state_changing:
            return True
    return False


_PACKAGE_MANAGERS = frozenset({
    "npm", "pnpm", "yarn", "bun", "pip", "pip3", "uv", "poetry", "cargo", "brew", "apt", "apt-get",
})
_PACKAGE_CHANGES = frozenset({
    "install", "i", "ci", "add", "remove", "uninstall", "rm", "un", "update", "up", "upgrade", "sync", "lock", "link",
    "unlink", "dedupe", "prune", "purge", "reinstall", "autoremove", "tap",
})
# What follows these is a program or script of the project, whatever it is called.
_RUNS_PROGRAM = frozenset({"run", "run-script", "exec", "test", "x", "dlx", "--"})


def _changes_packages(tokens: list[str]) -> bool:
    """Whether a package manager installs or changes packages, not only runs a script such as ``npm test``."""
    parts: list[list[str]] = [[]]
    for token in tokens:
        if token in {"&&", "||", ";", "|", "&", "(", ")"}:
            parts.append([])
        else:
            parts[-1].append(token.rstrip(";"))
            if token.endswith(";"):
                parts.append([])
    for part in parts:
        names = [Path(token).name.lower().removesuffix(".exe") for token in part]
        at = next((index for index, name in enumerate(names) if name in _PACKAGE_MANAGERS), None)
        # Before it stand only settings, ``sudo`` and the like, or ``python -m``.
        if at is None or any(name not in {"sudo", "env", "time", "python", "python3", "-m"} and "=" not in name for name in names[:at]):
            continue
        rest = names[at + 1:]
        if names[at] == "yarn" and not rest:
            return True
        for word in rest:
            if word in _RUNS_PROGRAM:
                break
            if word in _PACKAGE_CHANGES:
                return True
    return False


def _format_reason(
    tool_name: str,
    policy_reason: str,
    risk_flags: tuple[str, ...],
) -> str:
    suffix = f"; risks={', '.join(risk_flags)}" if risk_flags else ""
    return f"{tool_name}: {policy_reason}{suffix}"
