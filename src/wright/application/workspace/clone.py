"""Fetch a Git repository into a new folder, with the sign-ins of the person."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ...common.errors import coded

_SECONDS = 1800
# ``git@host:owner/name``, or an address with one of these schemes. Git runs commands for others, such as ``ext::``.
_ADDRESS = re.compile(r"(?:(?:https?|ssh)://[^\s/][^\s]*|[\w.-]+@[\w.-]+:[^\s]+)")
_NEEDS_SIGN_IN = ("could not read username", "authentication failed", "permission denied (", "terminal prompts disabled")


class CloneError(RuntimeError):
    """The repository was not fetched; the text says why."""


def _folder_name(address: str) -> str:
    name = re.split(r"[/:]", address.rstrip("/"))[-1].removesuffix(".git")
    return "" if name in {"", ".", ".."} else name


def clone_repository(address: str, parent: Path) -> Path:
    """The new folder below ``parent``. Raises CloneError, and then leaves nothing behind."""
    address = address.strip()
    name = _folder_name(address)
    if not _ADDRESS.fullmatch(address) or not name:
        raise coded(CloneError(f"This is not the address of a Git repository: {address}"), "error.clone_address")
    target = parent / name
    if target.exists():
        raise coded(CloneError(f"{target} already exists"), "error.clone_exists", path=target)
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ALLOW_PROTOCOL": "https:http:ssh"}
    # Nobody can answer: a new host is remembered, one whose key has changed is refused, and no password is asked for.
    environment.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes -oStrictHostKeyChecking=accept-new")
    try:
        done = subprocess.run(
            ["git", "clone", "--quiet", "--", address, str(target)], env={**environment, "LC_ALL": "C"},
            stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise coded(CloneError(f"git clone did not finish: {exc}"), "error.clone_failed", reason=exc) from exc
    if done.returncode:
        reason = done.stderr.strip() or f"git ended with code {done.returncode}"
        code = "error.clone_sign_in" if any(sign in reason.lower() for sign in _NEEDS_SIGN_IN) else "error.clone_failed"
        raise coded(CloneError(f"git clone failed: {reason}"), code, reason=reason)
    return target


__all__ = ["CloneError", "clone_repository"]
