"""Read and merge the pull request of a branch on GitHub."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.git import git_command
from ...domain.model.publication import PublicationError
from ...domain.model.pull_request import Check, CheckState, PullRequest, Remark
from .github import NETWORK_TIMEOUT, answer_of, call, signed_out
from .process import readable
from .publisher import destination
from .repository import SessionRepository

_REMOTE = "origin"
_LOG_LINES = 200
_REMARK_LIMIT = 8_000
_QUERY = """
query($owner: String!, $name: String!, $branch: String!) {
  repository(owner: $owner, name: $name) {
    viewerDefaultMergeMethod
    pullRequests(headRefName: $branch, first: 10, orderBy: {field: CREATED_AT, direction: DESC}) { nodes {
      number title url state isDraft baseRefName headRefOid isCrossRepository reviewDecision mergeable mergeStateStatus
      reviewThreads(first: 60) { nodes { id isResolved isOutdated path line
        comments(first: 20) { nodes { author { login } body url } } } }
      reviews(last: 20) { nodes { author { __typename login } body url state viewerDidAuthor } }
      comments(last: 20) { nodes { author { login } body url viewerDidAuthor } }
      commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
        __typename
        ... on CheckRun { databaseId name status conclusion detailsUrl title summary checkSuite { app { slug } } }
        ... on StatusContext { context state targetUrl description }
      } } } } } }
    } }
  }
}
"""
_RESOLVE = "mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread}) { thread { isResolved } } }"
_PASSED = frozenset({"SUCCESS"})
_SKIPPED = frozenset({"SKIPPED", "NEUTRAL", "STALE"})
_STAMP = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
# Bots keep their state in comments that GitHub does not show.
_HIDDEN = re.compile(r"<!--.*?-->", re.DOTALL)
_FOLDED = re.compile(r"<details\b[^>]*>(?:(?!<details\b).)*?</details>", re.DOTALL | re.IGNORECASE)
_TAG = re.compile(r"</?(?:details|summary|strong|b|em|i|sub|sup|br|p|div|span|picture|source|img|relative-time)\b[^>]*>", re.IGNORECASE)
_COLOR = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class GitHubPullRequests:
    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = environ

    def find(self, *, cwd: Path, roots: tuple[Path, ...]) -> PullRequest | None:
        repository = self._repository(cwd, roots)
        branch, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            address, _ = destination(repository, clean, _REMOTE)
            owner, _, name = address.slug.partition("/")
            answer = self._ask(repository, clean.path.parent, address.web_host, "graphql",
                               {"query": _QUERY, "variables": {"owner": owner, "name": name, "branch": branch}})
        found = _at(answer, "data", "repository") or {}
        nodes = [node for node in _nodes(found, "pullRequests") if not node.get("isCrossRepository")]
        chosen = next((node for node in nodes if node.get("state") == "OPEN"), None)
        if chosen is None:
            pushed = repository.recorded(_REMOTE).get(branch, "")
            chosen = next((node for node in nodes if commit in {node.get("headRefOid"), pushed}), None)
        return None if chosen is None else _pull_request(chosen, str(found.get("viewerDefaultMergeMethod") or "MERGE").lower())

    def failure_log(self, check: Check, *, cwd: Path, roots: tuple[Path, ...]) -> str:
        if not check.job:
            return ""
        repository = self._repository(cwd, roots)
        _, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            address, _ = destination(repository, clean, _REMOTE)
            done = call(repository, clean.path.parent, address.web_host, "GET", f"repos/{address.slug}/actions/jobs/{check.job}/logs")
        return "" if done.code else _telling_part(done.out)

    def merge(self, pull_request: PullRequest, *, cwd: Path, roots: tuple[Path, ...]) -> None:
        repository = self._repository(cwd, roots)
        _, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            address, _ = destination(repository, clean, _REMOTE)
            # GitHub refuses when the pull request has moved on from this commit.
            self._ask(repository, clean.path.parent, address.web_host, f"repos/{address.slug}/pulls/{pull_request.number}/merge",
                      {"sha": pull_request.commit, "merge_method": pull_request.merge_method}, method="PUT")

    def resolve(self, thread: str, *, cwd: Path, roots: tuple[Path, ...]) -> None:
        repository = self._repository(cwd, roots)
        _, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            address, _ = destination(repository, clean, _REMOTE)
            self._ask(repository, clean.path.parent, address.web_host, "graphql", {"query": _RESOLVE, "variables": {"thread": thread}})

    def fetch_base(self, base: str, *, cwd: Path, roots: tuple[Path, ...]) -> None:
        repository = self._repository(cwd, roots)
        _, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            address, _ = destination(repository, clean, _REMOTE)
        refspec = f"+refs/heads/{base}:refs/remotes/{_REMOTE}/{base}"
        try:
            done = subprocess.run(
                git_command(cwd, "fetch", "--quiet", "--no-tags", "--recurse-submodules=no", "--", address.url, refspec),
                capture_output=True, check=False, text=True, errors="replace", timeout=NETWORK_TIMEOUT, stdin=subprocess.DEVNULL,
                env={**repository.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "https:ssh"}, start_new_session=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise coded(PublicationError("The remote did not answer"), "error.remote_unreachable", detail="") from exc
        if done.returncode:
            detail = readable(done.stderr, repository.environ)
            raise coded(PublicationError(f"The remote could not be reached.\n{detail}"), "error.remote_unreachable", detail=detail)

    def _repository(self, cwd: Path, roots: tuple[Path, ...]) -> SessionRepository:
        return SessionRepository(cwd, roots, dict(os.environ if self._environ is None else self._environ))

    def _ask(self, repository: SessionRepository, folder: Path, host: str, path: str, fields: dict[str, Any],
             method: str = "POST") -> Any:
        done = call(repository, folder, host, method, path, fields)
        answer, err = answer_of(done)
        if done.code == 0 and isinstance(answer, dict) and not (answer.get("errors") and not answer.get("data")):
            return answer
        detail = readable(err, repository.environ)
        if signed_out(done.code, err):
            raise coded(PublicationError(f"gh is not signed in to {host}. The user can run `gh auth login`"),
                        "error.gh_signed_out", detail=detail)
        raise coded(PublicationError(f"GitHub refused the request.\n{detail}"), "error.github_refused", detail=detail)


def _pull_request(node: dict[str, Any], method: str) -> PullRequest:
    commits = _nodes(node, "commits")
    rollup = _at(commits[0], "commit", "statusCheckRollup") if commits else None
    return PullRequest(
        number=int(node.get("number") or 0), title=str(node.get("title") or ""), url=_https(node.get("url")),
        state={"OPEN": "open", "MERGED": "merged"}.get(str(node.get("state")), "closed"),  # type: ignore[arg-type]
        draft=bool(node.get("isDraft")), base=str(node.get("baseRefName") or ""), commit=str(node.get("headRefOid") or ""),
        checks=tuple(_newest(_check(item) for item in _nodes(rollup or {}, "contexts"))), remarks=tuple(_remarks(node)),
        review=str(node.get("reviewDecision") or "").lower(), merge=_mergeable(node), merge_method=method,
    )


def _mergeable(node: dict[str, Any]) -> str:
    status = node.get("mergeStateStatus")
    if node.get("mergeable") == "CONFLICTING" or status == "DIRTY":
        return "conflicts"
    if node.get("mergeable") != "MERGEABLE":
        return "unknown"
    return {"BLOCKED": "blocked", "BEHIND": "behind", "DRAFT": "blocked"}.get(str(status), "ready")


def _check(item: dict[str, Any]) -> Check:
    if item.get("__typename") == "StatusContext":
        states: dict[Any, CheckState] = {"SUCCESS": "passed", "PENDING": "running", "EXPECTED": "running"}
        return Check(str(item.get("context") or ""), states.get(item.get("state"), "failed"),
                     _https(item.get("targetUrl")), summary=str(item.get("description") or ""))
    conclusion = item.get("conclusion")
    state: CheckState = "running"
    if item.get("status") == "COMPLETED":
        state = "passed" if conclusion in _PASSED else "skipped" if conclusion in _SKIPPED else "failed"
    ours = _at(item, "checkSuite", "app", "slug") == "github-actions"
    summary = "\n".join(str(item[key]) for key in ("title", "summary") if item.get(key))
    return Check(str(item.get("name") or ""), state, _https(item.get("detailsUrl")),
                 job=int(item.get("databaseId") or 0) if ours else 0, summary=summary[:_REMARK_LIMIT])


def _newest(checks: Any) -> list[Check]:
    """A check that ran again is listed once, as it went last."""
    latest: dict[str, Check] = {}
    for check in checks:
        latest.pop(check.name, None)
        latest[check.name] = check
    return list(latest.values())


def _remarks(node: dict[str, Any]) -> list[Remark]:
    found = []
    at_lines = {_author(item) for thread in _nodes(node, "reviewThreads") for item in _nodes(thread, "comments")[:1]}
    for thread in _nodes(node, "reviewThreads"):
        said = _nodes(thread, "comments")
        if thread.get("isResolved") or not said:
            continue
        text = "\n\n".join(f"{_author(item)}: {_plain(item)}" for item in said) if len(said) > 1 else _plain(said[0])
        found.append(Remark(_author(said[0]), text[:_REMARK_LIMIT], _https(said[0].get("url")), str(thread.get("path") or ""),
                            thread.get("line"), str(thread.get("id") or "")))
    for item in [*_nodes(node, "reviews"), *_nodes(node, "comments")]:
        # Above its comments at the lines, a bot only says that there are some.
        if _at(item, "author", "__typename") == "Bot" and _author(item) in at_lines:
            continue
        if _says_something(item) and not item.get("viewerDidAuthor") and item.get("state") != "DISMISSED":
            found.append(Remark(_author(item), _plain(item)[:_REMARK_LIMIT], _https(item.get("url"))))
    return found


def _says_something(item: dict[str, Any]) -> bool:
    """Whether a comment has words outside of what is folded away: a bot's status report has none."""
    text = _HIDDEN.sub("", str(item.get("body") or ""))
    while text != (text := _FOLDED.sub("", text)):
        pass
    return bool(_TAG.sub("", text).strip())


def _plain(item: dict[str, Any]) -> str:
    """The Markdown of a comment without the HTML that only GitHub's page understands."""
    text = _TAG.sub("", _HIDDEN.sub("", str(item.get("body") or "")))
    return re.sub(r"\n[ \t]*(?:\n[ \t]*)+\n", "\n\n", text).strip()


def _telling_part(log: str) -> str:
    """The end of a log up to its last error: what follows is only the runner cleaning up."""
    lines = [_COLOR.sub("", _STAMP.sub("", line)) for line in log.splitlines()]
    last = max((index for index, line in enumerate(lines) if line.startswith("##[error]")), default=len(lines) - 1)
    return "\n".join(lines[max(0, last + 1 - _LOG_LINES):last + 1])


def _author(item: dict[str, Any]) -> str:
    return str(_at(item, "author", "login") or "ghost")


def _at(value: Any, *keys: str) -> Any:
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _nodes(value: Any, key: str) -> list[dict[str, Any]]:
    return [node for node in _at(value, key, "nodes") or [] if isinstance(node, dict)]


def _https(value: Any) -> str:
    """Only a web address may become a link on the page."""
    text = str(value or "")
    return text if re.fullmatch(r"https?://[\x21-\x7e]+", text) else ""


__all__ = ["GitHubPullRequests"]
