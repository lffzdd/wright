"""What leaves the machine when Wright pushes a branch or opens a pull request.

A ``Publication`` is resolved before anyone is asked, shown on the approval,
carried by the grant, and compared with the repository again right before it is
sent. It never holds a credential.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import Any, Literal

PublicationKind = Literal["push", "pull_request"]


class PublicationError(RuntimeError):
    """The push or pull request cannot go ahead. The text is safe to show."""


@dataclass(frozen=True)
class PublicationRequest:
    """The part the agent chooses. Everything else is read from the repository."""

    kind: PublicationKind
    remote: str = "origin"
    title: str = ""
    body: str = ""
    base: str = ""
    base_remote: str = ""
    draft: bool = False


@dataclass(frozen=True)
class PublishedCommit:
    sha: str
    subject: str


@dataclass(frozen=True)
class Publication:
    request: PublicationRequest
    url: str
    host: str
    port: int
    branch: str
    commit: str
    # The newest commits, for display; ``commits_digest`` covers all of them.
    commits: tuple[PublishedCommit, ...]
    commit_count: int
    commits_digest: str = field(repr=False)
    # The address in the repository's configuration, when it is not ``url``.
    configured_url: str = ""
    new_branch: bool = False
    # Pull requests only: "host/owner/name" that receives it, and "owner:branch".
    repository: str = ""
    head: str = ""
    # Whether this goes to ``origin`` of the project's own repository. Decided when
    # planned; the comparison before sending covers the address itself.
    own: bool = field(default=False, compare=False)

    @property
    def destination(self) -> str:
        """What a remembered approval covers: any branch there, nothing elsewhere."""
        return self.url if self.request.kind == "push" else self.repository

    @property
    def subject(self) -> str:
        """The equivalent command: what the user reads and what Shell deny rules match."""
        if self.request.kind == "push":
            argv = ["git", "push", self.request.remote, self.branch]
        else:
            argv = ["gh", "pr", "create", "--repo", self.repository, "--base", self.request.base, "--head", self.head]
        return shlex.join(argv)

    def to_display(self) -> dict[str, Any]:
        """Structured fields for interfaces, which label them in the user's language."""
        payload: dict[str, Any] = {
            "kind": self.request.kind,
            "remote": self.request.remote,
            "url": self.url,
            "configured_url": self.configured_url,
            "branch": self.branch,
            "new_branch": self.new_branch,
            "commit": self.commit,
            "commit_count": self.commit_count,
            "commits": [{"sha": item.sha, "subject": item.subject} for item in self.commits],
        }
        if self.request.kind == "pull_request":
            payload.update(
                repository=self.repository, base=self.request.base, head=self.head,
                title=self.request.title, body=self.request.body, draft=self.request.draft,
            )
        return payload


__all__ = ["Publication", "PublicationError", "PublicationKind", "PublicationRequest", "PublishedCommit"]
