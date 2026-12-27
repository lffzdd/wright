"""An open or finished pull request, as a page shows it."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

CheckState = Literal["passed", "failed", "running", "skipped"]


@dataclass(frozen=True)
class Check:
    name: str
    state: CheckState
    url: str = ""
    # The GitHub Actions job whose log says why; 0 for a check of somebody else.
    job: int = 0
    summary: str = ""


@dataclass(frozen=True)
class Remark:
    """Something a person or a bot wrote that nobody has marked as resolved."""

    author: str
    text: str
    url: str = ""
    path: str = ""
    line: int | None = None
    # The thread at a line that can be marked as resolved.
    thread: str = ""


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    url: str
    state: Literal["open", "merged", "closed"]
    draft: bool
    base: str
    # The newest commit GitHub has of it.
    commit: str
    checks: tuple[Check, ...] = ()
    remarks: tuple[Remark, ...] = ()
    # "approved", "changes_requested", "review_required" or "".
    review: str = ""
    # Whether GitHub can merge it: "ready", "conflicts", "blocked", "behind" or "unknown".
    merge: str = "unknown"
    merge_method: str = "merge"

    def failed(self) -> tuple[Check, ...]:
        return tuple(check for check in self.checks if check.state == "failed")

    def to_display(self) -> dict[str, Any]:
        return asdict(self)


__all__ = ["Check", "CheckState", "PullRequest", "Remark"]
