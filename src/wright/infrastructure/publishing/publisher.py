"""Push a branch or open a pull request, exactly as the user approved it."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from ...domain.model.publication import (
    Publication,
    PublicationError,
    PublicationRequest,
    PublishedCommit,
)
from .address import RemoteAddress, parse_address, refuse_embedded_credential
from .process import Interrupted, find_program, readable, run
from .repository import CleanRepository, SessionRepository

_SHOWN_COMMITS = 50
_NETWORK_TIMEOUT = 120
_PUSH_TIMEOUT = 1800
_TITLE_LIMIT, _BODY_LIMIT = 256, 60_000
_COMPARED_BRANCHES = 50
_DEBUG_VARIABLES = frozenset({"GH_DEBUG", "DEBUG", "GH_HOST", "GH_REPO", "GH_FORCE_TTY"})
_ENTERPRISE_TOKENS = frozenset({"GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"})


def _own_slug(publication: Publication) -> str:
    address = parse_address(publication.url)
    return f"{address.web_host}/{address.slug}"


@dataclass(frozen=True)
class _Plan:
    publication: Publication
    commits: frozenset[str]


@dataclass
class _Learned:
    """What a remote was seen to hold after an approved call reached it."""

    pushed: dict[str, str] = field(default_factory=dict)
    # Set when the local record claimed more than the remote had; replaces the record.
    holds: frozenset[str] | None = None


class GitPublisher:
    """``plan`` stays offline; ``publish`` checks the plan again and then sends it."""

    def __init__(self, *, environ: Mapping[str, str] | None = None) -> None:
        self._environ = environ
        self._learned: dict[str, _Learned] = {}

    def _repository(self, cwd: Path, roots: tuple[Path, ...]) -> SessionRepository:
        return SessionRepository(cwd, roots, dict(os.environ if self._environ is None else self._environ))

    def plan(self, request: PublicationRequest, *, cwd: Path, roots: tuple[Path, ...],
             project_root: Path | None = None) -> Publication:
        repository = self._repository(cwd, roots)
        if request.kind == "pull_request":
            _check_text(request)
            _github_cli(repository)
        branch, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            publication = self._plan(request, repository, clean, branch, commit).publication
        own = (request.remote == "origin" and project_root is not None and repository.belongs_to(project_root)
               and (request.kind == "push" or publication.repository == _own_slug(publication)))
        return replace(publication, own=own)

    def publish(
        self, publication: Publication, *, cwd: Path, roots: tuple[Path, ...],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> dict[str, Any]:
        repository = self._repository(cwd, roots)
        branch, commit = repository.branch()
        with repository.clean_copy(commit=commit) as clean:
            plan = self._plan(publication.request, repository, clean, branch, commit)
            if plan.publication != publication:
                raise PublicationError(
                    f"{_difference(publication, plan.publication)} after the approval, so nothing was sent. "
                    "Look at the branch again before asking again"
                )
            if publication.request.kind == "push":
                return self._push(plan, repository, clean, cancelled)
            return self._open(plan, repository, clean, cancelled)

    # --- what would be sent ---------------------------------------------

    def _plan(self, request: PublicationRequest, repository: SessionRepository, clean: CleanRepository,
              branch: str, commit: str) -> _Plan:
        address, configured = _destination(repository, clean, request.remote)
        target, head = address, ""
        if request.kind == "push":
            recorded = self._recorded(repository, request.remote, address.url)
            previous = recorded.get(branch, "")
            if previous == commit:
                raise PublicationError(f"{request.remote}/{branch} already has every commit; there is nothing to push")
            if previous and clean.has(previous) and not clean.contains(commit, previous):
                raise PublicationError(
                    f"{request.remote}/{branch} has commits that this branch does not. Wright never force-pushes. "
                    "If that record is out of date, the user can refresh it with `git fetch --prune`"
                )
            learned = self._learned.get(address.url)
            known = recorded.values() if learned is None or learned.holds is None else learned.holds
            new_branch = not previous
        else:
            base_remote = request.base_remote or request.remote
            if base_remote != request.remote:
                target, _ = _destination(repository, clean, base_remote)
            if target.web_host != address.web_host:
                raise PublicationError("The branch and the repository for the pull request are on different hosts")
            recorded = repository.recorded(base_remote)
            if request.base not in recorded:
                raise PublicationError(f"There is no local record of {base_remote}/{request.base}; check the base branch")
            if (target.slug, request.base) == (address.slug, branch):
                raise PublicationError("The base of a pull request cannot be the branch itself; create a branch first")
            head = f"{address.slug.split('/')[0]}:{branch}"
            known, new_branch = [recorded[request.base]], False
        commits = clean.new_commits(commit, known)
        if not commits and request.kind == "pull_request":
            raise PublicationError(f"{branch} has no commits that {request.base} lacks; there is nothing to propose")
        shown = commits[:_SHOWN_COMMITS]
        return _Plan(Publication(
            request, address.url, address.host, address.port, branch, commit,
            tuple(PublishedCommit(sha, visible(subject)) for sha, subject in zip(shown, clean.subjects(shown), strict=True)),
            len(commits), hashlib.sha256("\n".join(commits).encode()).hexdigest(),
            configured_url="" if configured == address.url else configured, new_branch=new_branch,
            repository=f"{target.web_host}/{target.slug}" if head else "", head=head,
        ), frozenset(commits))

    def _recorded(self, repository: SessionRepository, remote: str, url: str) -> dict[str, str]:
        learned = self._learned.get(url)
        return {**repository.recorded(remote), **(learned.pushed if learned else {})}

    # --- sending ----------------------------------------------------------

    def _live(self, repository: SessionRepository, clean: CleanRepository, url: str,
              cancelled: Callable[[], bool]) -> dict[str, str]:
        found = clean.git("ls-remote", "--heads", "--", url, timeout=_NETWORK_TIMEOUT, cancelled=cancelled)
        if found.code:
            raise PublicationError(
                f"The remote could not be reached with the user's Git sign-in; nothing was sent.\n{readable(found.err, repository.environ)}"
            )
        pairs = (line.split("\t", 1) for line in found.out.splitlines() if "\t" in line)
        return {ref.removeprefix("refs/heads/"): sha for sha, ref in pairs if ref.startswith("refs/heads/")}

    def _push(self, plan: _Plan, repository: SessionRepository, clean: CleanRepository,
              cancelled: Callable[[], bool]) -> dict[str, Any]:
        publication = plan.publication
        url, branch, commit = publication.url, publication.branch, publication.commit
        learned = self._learned.setdefault(url, _Learned())
        live = self._live(repository, clean, url, cancelled)
        current = live.get(branch, "")
        result = {"remote": publication.request.remote, "url": url, "branch": branch, "commit": commit}
        if current == commit:
            learned.pushed[branch] = commit
            return {**result, "pushed": True, "note": "The remote already had this commit"}
        if current and not (clean.has(current) and clean.contains(commit, current)):
            learned.pushed[branch] = current
            raise PublicationError(
                f"{publication.request.remote}/{branch} has commits that this branch does not, so nothing was pushed. "
                "The user can fetch them; Wright never force-pushes"
            )
        # The approval listed commits by the local record, which the session can edit.
        # Only what the remote itself reports decides whether that list was complete.
        extra = frozenset(clean.new_commits(commit, live.values())) - plan.commits
        if extra:
            holds = self._compare(plan, repository, live, cancelled)
            extra = frozenset(clean.new_commits(commit, holds)) - plan.commits
            if extra:
                learned.holds = holds
                learned.pushed = {name: sha for name, sha in live.items() if name == branch}
                raise PublicationError(
                    f"The remote lacks {len(extra)} more commits than the approval listed, because the local record of "
                    "the remote is out of date. Nothing was pushed. Asking again lists every commit"
                )
        try:
            pushed = clean.git(
                "-c", "push.negotiate=true", "push", "--porcelain", "--no-verify", "--no-follow-tags", "--no-signed",
                "--no-force", "--no-force-with-lease", "--recurse-submodules=no", "--", url,
                f"{commit}:refs/heads/{branch}", timeout=_PUSH_TIMEOUT, cancelled=cancelled,
            )
        except Interrupted as exc:
            raise PublicationError("The push was stopped before it finished; check whether the remote has the branch") from exc
        if pushed.code:
            detail = readable(f"{pushed.out}\n{pushed.err}", repository.environ)
            raise PublicationError(f"The push failed.\n{detail}")
        learned.pushed[branch] = commit
        learned.holds = None
        return {**result, "pushed": True, "new_branch": not current, "commits": publication.commit_count}

    def _compare(self, plan: _Plan, repository: SessionRepository, live: dict[str, str],
                 cancelled: Callable[[], bool]) -> frozenset[str]:
        """Commits the remote certainly holds, fetching its newer branches to find out.

        A branch that moved on since the last fetch has a commit we lack, and only
        its history tells that it still contains what the local record says.
        """
        publication = plan.publication
        recorded = repository.recorded(publication.request.remote)
        with repository.clean_copy(commit=publication.commit) as scratch:
            moved = [name for name, sha in recorded.items() if live.get(name, sha) != sha and not scratch.has(live[name])]
            # Recorded branches are what the negotiation offers as already present.
            lines = "".join(f"update refs/heads/recorded/{index} {recorded[name]}\n"
                            for index, name in enumerate(moved) if scratch.has(recorded[name]))
            scratch.git("update-ref", "--stdin", stdin=lines)
            moved.sort(key=lambda name: (name not in {"main", "master"}, name))
            wanted = [f"+refs/heads/{name}:refs/heads/live/{index}" for index, name in enumerate(moved[:_COMPARED_BRANCHES])]
            if wanted:
                scratch.git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--recurse-submodules=no",
                            "--filter=tree:0", "--", publication.url, *wanted, timeout=_NETWORK_TIMEOUT, cancelled=cancelled)
            boundary = scratch.git("rev-list", "--boundary", "--ignore-missing", "--stdin",
                                   stdin="\n".join([publication.commit, *(f"^{sha}" for sha in live.values())]) + "\n")
            shared = {line[1:] for line in boundary.out.splitlines() if line.startswith("-")}
        return frozenset({*live.values(), *shared})

    def _open(self, plan: _Plan, repository: SessionRepository, clean: CleanRepository,
              cancelled: Callable[[], bool]) -> dict[str, Any]:
        publication, request = plan.publication, plan.publication.request
        live = self._live(repository, clean, publication.url, cancelled).get(publication.branch)
        if live != publication.commit:
            state = "has other commits" if live else "does not exist yet"
            raise PublicationError(
                f"{request.remote}/{publication.branch} {state} on the remote, so no pull request was opened. Push the branch first"
            )
        host, _, slug = publication.repository.partition("/")
        fields = {"title": request.title, "body": request.body, "head": publication.head, "base": request.base, "draft": request.draft}
        compare = f"https://{publication.repository}/compare/{quote(request.base)}...{quote(publication.head)}?expand=1"
        try:
            code, answer, err = self._github(repository, clean, host, "POST", f"repos/{slug}/pulls", fields, cancelled)
        except Interrupted as exc:
            raise PublicationError("The request was stopped before GitHub answered; check whether the pull request exists") from exc
        if code == 0 and isinstance(answer, dict) and (link := _link(answer, host)):
            result = {"opened": True, "url": link, "number": answer.get("number"), "repository": publication.repository,
                      "base": request.base, "head": publication.head, "draft": request.draft, "commit": publication.commit}
            opened_at = (answer.get("head") or {}).get("sha")
            if opened_at and opened_at != publication.commit:
                result["note"] = "Someone pushed to the branch meanwhile; the pull request shows a newer commit"
            return result
        if existing := self._existing(repository, clean, host, slug, publication, cancelled):
            raise PublicationError(f"The branch already has an open pull request: {existing}. No new one was opened")
        raise PublicationError(
            f"GitHub did not open the pull request.\n{readable(err, repository.environ)}\n"
            f"If gh is not signed in, the user can run `gh auth login` in their own terminal, or open it here: {compare}"
        )

    def _existing(self, repository, clean, host, slug, publication, cancelled) -> str:
        query = f"repos/{slug}/pulls?state=open&base={quote(publication.request.base, safe='')}&head={quote(publication.head, safe=':')}"
        code, answer, _ = self._github(repository, clean, host, "GET", query, None, cancelled)
        return _link(answer[0], host) if code == 0 and isinstance(answer, list) and answer and isinstance(answer[0], dict) else ""

    def _github(self, repository: SessionRepository, clean: CleanRepository, host: str, method: str, path: str,
                fields: dict[str, Any] | None, cancelled: Callable[[], bool]) -> tuple[int, Any, str]:
        """One fixed API call. ``gh`` adds the sign-in itself; Wright never sees it."""
        environ = repository.environ
        # gh sends an enterprise token to whichever other host it is pointed at.
        dropped = _DEBUG_VARIABLES | (_ENTERPRISE_TOKENS if environ.get("GH_HOST", "").lower() != host else frozenset())
        env = {key: value for key, value in environ.items() if not key.startswith("GIT_") and key not in dropped}
        env.update(PATH=repository.path, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1", GH_PAGER="cat")
        argv = [_github_cli(repository), "api", "--hostname", host, "--method", method,
                "--header", "Accept: application/vnd.github+json", path]
        if fields is not None:
            argv += ["--input", "-"]
        done = run(argv, env=env, cwd=clean.path.parent, stdin=json.dumps(fields) if fields is not None else "",
                   timeout=_NETWORK_TIMEOUT, cancelled=cancelled)
        try:
            answer = json.loads(done.out)
        except ValueError:
            answer = None
        detail = done.err
        if done.code and isinstance(answer, dict):
            detail += "\n" + "\n".join(str(item.get("message", "")) for item in answer.get("errors") or [] if isinstance(item, dict))
        return done.code, answer, detail


def _destination(repository: SessionRepository, clean: CleanRepository, name: str) -> tuple[RemoteAddress, str]:
    setting = repository.remote(name)
    for value in (setting.url, setting.push_url):
        refuse_embedded_credential(value)
    return parse_address(clean.push_address(setting)), visible(setting.url)


def _github_cli(repository: SessionRepository) -> str:
    found = find_program("gh", repository.path, repository.roots)
    if found is None:
        raise PublicationError(
            "The GitHub CLI (gh) is not installed, so Wright cannot open pull requests. "
            "Give the user the title and text, and the link to open it on GitHub"
        )
    return found


def _check_text(request: PublicationRequest) -> None:
    """Only text that looks the same on the approval as on GitHub."""
    if not request.title.strip() or len(request.title) > _TITLE_LIMIT or "\n" in request.title:
        raise PublicationError(f"The title must be one line of at most {_TITLE_LIMIT} characters")
    if len(request.body) > _BODY_LIMIT:
        raise PublicationError(f"The body must have at most {_BODY_LIMIT} characters")
    for name, text in (("title", request.title), ("body", request.body)):
        if any(_invisible(char) for char in text.replace("\r\n", "\n") if char not in "\n\t"):
            raise PublicationError(f"The {name} contains control or text-direction characters; remove them")


def _invisible(char: str) -> bool:
    """Characters that hide or reorder the text around them. Joiners in emoji and scripts are fine."""
    category = unicodedata.category(char)
    return category in {"Cc", "Zl", "Zp"} or (category == "Cf" and char not in "\u200c\u200d")


def visible(text: str) -> str:
    """Commit text for display: hidden characters appear as escapes."""
    return "".join(f"\\u{ord(char):04x}" if _invisible(char) else char for char in text)[:300]


def _link(answer: dict[str, Any], host: str) -> str:
    link = str(answer.get("html_url") or "")
    return link if re.fullmatch(r"https://[\x21-\x7e]+", link) and urlsplit(link).hostname == host else ""


def _difference(approved: Publication, now: Publication) -> str:
    if approved.branch != now.branch:
        return "Another branch was checked out"
    if approved.commit != now.commit:
        return "The branch moved"
    if (approved.url, approved.repository) != (now.url, now.repository):
        return "The remote address changed"
    return "The commits to publish changed"


__all__ = ["GitPublisher", "visible"]
