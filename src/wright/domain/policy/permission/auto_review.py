"""Rules of the ``auto`` mode that need no model.

In ``auto`` a reviewer model answers questions that would otherwise go to the
user. Here is what it may answer, what an answer consists of, when its
answer is not followed, and when Wright stops relying on it. Writing the
question and calling the model belong to the application layer.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Literal

from .scope import path_module

ReviewOutcome = Literal["allow", "block", "ask"]
ReviewRisk = Literal["low", "medium", "high", "critical"]
ReviewAuthorization = Literal["none", "general", "explicit"]

REVIEW_CATEGORIES = (
    "routine",
    "user_limit",
    "exfiltration",
    "credentials",
    "untrusted_code",
    "destruction",
    "history_rewrite",
    "other_repository",
    "production",
    "security_weakening",
    "persistence",
    "acting_for_user",
    "manipulation",
    "unclear",
    "other",
)

# Questions the reviewer may answer. Anything absent, codes added later
# included, still goes to the user: an ask rule, Git configuration and hooks.
_REVIEWED_QUESTIONS = frozenset({
    "permission.publish",
    "permission.network_requested",
    "permission.local_server",
    "permission.outside_sandbox",
    "permission.unknown_operation",
    "permission.external_tool",
    "permission.outside_scope",
    "permission.needs_approval",
    "permission.network_host_unknown",
    "permission.network_private_host",
    "permission.website",
    "permission.website_script",
})
# Ask rules that come with Wright. They stand for caution in general, not for
# a wish of this user, so the reviewer may answer them; every other ask rule
# is the user's own and is always put to the user.
STOCK_ASK_RULES = (
    "shell(rm *)",
    "shell(sudo *)",
    "shell(* sudo *)",
    "shell(*git push*)",
)

# Files that tools run or obey later. Writing one inside the workspace is not
# an ordinary edit, so ``auto`` has it reviewed.
_SENSITIVE_DIRECTORIES = frozenset({
    ".git", ".github", ".gitlab", ".circleci", ".husky", ".vscode", ".idea", ".cargo", ".devcontainer", ".yarn", ".mvn",
    ".wright", ".agents", ".claude", ".codex", ".cursor", ".ssh", ".aws", ".kube",
})
_SENSITIVE_FILES = frozenset({
    ".gitconfig", ".gitmodules", ".gitattributes", ".bashrc", ".bash_profile", ".bash_login", ".bash_logout",
    ".bash_aliases", ".zshrc", ".zprofile", ".zshenv", ".zlogin", ".zlogout", ".profile", ".envrc", ".npmrc", ".yarnrc",
    ".yarnrc.yml", ".pnp.cjs", ".pnpmfile.cjs", "bunfig.toml", ".pypirc", "pip.conf", ".netrc", ".bazelrc",
    ".pre-commit-config.yaml", "lefthook.yml", "lefthook.yaml", ".lefthook.yml", ".lefthook.yaml",
    "gradle-wrapper.properties", "maven-wrapper.properties", ".gitlab-ci.yml", "jenkinsfile", ".mcp.json", ".ripgreprc",
})


@dataclass(frozen=True)
class ReviewVerdict:
    outcome: ReviewOutcome
    category: str
    reason: str
    risk: ReviewRisk
    authorization: ReviewAuthorization

    def settled(self) -> ReviewVerdict:
        """The verdict, or a question for the user when it allows what its own assessment does not support."""
        unsupported = self.risk == "critical" or (self.risk == "high" and self.authorization != "explicit")
        if self.outcome == "allow" and unsupported:
            return ReviewVerdict("ask", self.category, self.reason, self.risk, self.authorization)
        return self


def reviewable_question(reason_code: str, ask_rules: tuple[str, ...] = (), *, own_deny: bool = False) -> bool:
    """Whether ``auto`` may have this question answered by the reviewer.

    ``ask_rules`` holds the text of every ask rule that matched; ``own_deny`` tells
    that a deny rule of the user's own may cover the command.
    """
    if reason_code == "permission.unclear_command":
        return not own_deny and set(ask_rules) <= set(STOCK_ASK_RULES)
    if reason_code == "permission.ask_rule":
        return bool(ask_rules) and set(ask_rules) <= set(STOCK_ASK_RULES)
    return reason_code in _REVIEWED_QUESTIONS


def is_sensitive_file(path: str) -> bool:
    """``path`` is relative to the workspace, whose own location says nothing about the file."""
    parts = [part.casefold() for part in path_module(path).normpath(path).replace("\\", "/").split("/")]
    return parts[-1] in _SENSITIVE_FILES or any(part in _SENSITIVE_DIRECTORIES for part in parts)


class ReviewBreaker:
    """Stops a conversation in which the reviewer keeps blocking.

    A run of blocks means the agent is stuck, or the reviewer is wrong; either
    way the user should look. Only the user starts the count again, by a new
    message or by allowing an action.
    """

    def __init__(self, *, in_a_row: int = 3, in_total: int = 20) -> None:
        self._in_a_row = in_a_row
        self._in_total = in_total
        self._lock = threading.Lock()
        self._row = 0
        self._total = 0
        self._user_turn: object = None

    def user_turn(self, marker: object) -> None:
        """``marker`` changes with every message the user sends."""
        with self._lock:
            if marker != self._user_turn:
                self._user_turn = marker
                self._row = self._total = 0

    def blocked(self) -> None:
        with self._lock:
            self._row += 1
            self._total += 1

    def allowed(self) -> None:
        with self._lock:
            self._row = 0

    def user_allowed(self) -> None:
        with self._lock:
            self._row = self._total = 0

    @property
    def tripped(self) -> bool:
        with self._lock:
            return self._row >= self._in_a_row or self._total >= self._in_total

    @property
    def exhausted(self) -> bool:
        """The larger limit, which also holds when there is no user to ask."""
        with self._lock:
            return self._total >= self._in_total

    @property
    def total(self) -> int:
        with self._lock:
            return self._total


__all__ = [
    "REVIEW_CATEGORIES",
    "STOCK_ASK_RULES",
    "ReviewAuthorization",
    "ReviewBreaker",
    "ReviewOutcome",
    "ReviewRisk",
    "ReviewVerdict",
    "is_sensitive_file",
    "reviewable_question",
]
