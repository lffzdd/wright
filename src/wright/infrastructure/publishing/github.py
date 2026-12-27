"""Calls to GitHub's API through ``gh``, which adds the user's sign-in itself; Wright never sees it."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...domain.model.publication import PublicationError
from .process import Completed, find_program, run
from .repository import SessionRepository

NETWORK_TIMEOUT = 120
_DEBUG_VARIABLES = frozenset({"GH_DEBUG", "DEBUG", "GH_HOST", "GH_REPO", "GH_FORCE_TTY"})
_ENTERPRISE_TOKENS = frozenset({"GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"})


def github_cli(repository: SessionRepository) -> str:
    found = find_program("gh", repository.path, repository.roots)
    if found is None:
        raise coded(PublicationError(
            "The GitHub CLI (gh) is not installed, so Wright cannot open pull requests. "
            "Give the user the title and text, and the link to open it on GitHub"
        ), "error.gh_missing")
    return found


def call(
    repository: SessionRepository, folder: Path, host: str, method: str, path: str,
    fields: dict[str, Any] | None = None, cancelled: Callable[[], bool] = lambda: False,
) -> Completed:
    """One fixed API call, made from ``folder``, which the session cannot write to."""
    environ = repository.environ
    # gh sends an enterprise token to whichever other host it is pointed at.
    dropped = _DEBUG_VARIABLES | (_ENTERPRISE_TOKENS if environ.get("GH_HOST", "").lower() != host else frozenset())
    env = {key: value for key, value in environ.items() if not key.startswith("GIT_") and key not in dropped}
    env.update(PATH=repository.path, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1", GH_PAGER="cat")
    argv = [github_cli(repository), "api", "--hostname", host, "--method", method,
            "--header", "Accept: application/vnd.github+json", path]
    if fields is not None:
        argv += ["--input", "-"]
    return run(argv, env=env, cwd=folder, stdin=json.dumps(fields) if fields is not None else "",
               timeout=NETWORK_TIMEOUT, cancelled=cancelled)


def answer_of(done: Completed) -> tuple[Any, str]:
    """The JSON that came back, and what went wrong, in words."""
    try:
        answer = json.loads(done.out)
    except ValueError:
        answer = None
    detail = done.err
    if isinstance(answer, dict) and (done.code or answer.get("errors")):
        errors = [str(item.get("message", "")) for item in answer.get("errors") or [] if isinstance(item, dict)]
        detail = "\n".join(filter(None, [detail, *errors]))
    return answer, detail


def signed_out(code: int, detail: str) -> bool:
    return bool(code) and ("gh auth login" in detail or "HTTP 401" in detail)


__all__ = ["NETWORK_TIMEOUT", "answer_of", "call", "github_cli", "signed_out"]
