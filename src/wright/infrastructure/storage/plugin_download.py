"""Get one commit of the repository that a plugin or a list of plugins is in."""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Sequence
from pathlib import Path

from ...common.errors import coded
from ...domain.model.plugin import PluginError
from ...domain.model.publication import PublicationError
from ..publishing.process import readable, run

_GIT_SECONDS = 300


def repository_url(source: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9_.][\w.-]*", source):
        return f"https://github.com/{source}"
    if re.match(r"(?:https|ssh|file)://[^-\s]", source) or re.match(r"[\w.-]+@[\w.-]+:[^-\s]", source):
        return source
    raise coded(PluginError(
        f"{source!r} is neither a folder nor a repository. Write OWNER/REPO, an https:// address or a folder"
    ), "error.plugin_source", source=source)


def same_repository(source: str, other: str) -> bool:
    """Whether two ways of writing a source mean one repository."""

    def plain(value: str) -> str:
        try:
            value = repository_url(value)
        except PluginError:
            pass
        return value.rstrip("/").removesuffix(".git").casefold()

    return plain(source) == plain(other)


def download(url: str, ref: str, target: Path, only: Sequence[str] = ()) -> str:
    """One commit of a repository, without its history. Returns the commit.

    With ``only``, patterns as in ``.gitignore``, the other files are left out. A
    server that supports it is not even asked for them.
    """
    git = shutil.which("git")
    if git is None:
        raise coded(PluginError("git is not installed"), "error.plugin_git")
    if ref.startswith("-"):
        raise PluginError(f"{ref!r} is not a branch, tag or commit")
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    target.mkdir()

    def call(*arguments: str) -> str:
        try:
            done = run([git, "-c", "core.hooksPath=/dev/null", *arguments], env=environment, cwd=target, timeout=_GIT_SECONDS)
        except PublicationError as exc:
            raise PluginError(str(exc)) from exc
        if done.code:
            reason = readable(done.err, environment, 500)
            raise coded(PluginError(f"{url} could not be downloaded: {reason}"), "error.plugin_download", source=url, reason=reason)
        return done.out.strip()

    call("init", "--quiet")
    if only:
        call("remote", "add", "origin", url)
        call("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", ref or "HEAD")
        call("sparse-checkout", "set", "--no-cone", *only)
    else:
        call("fetch", "--quiet", "--depth", "1", url, ref or "HEAD")
    call("checkout", "--quiet", "FETCH_HEAD")
    return call("rev-parse", "HEAD")


__all__ = ["download", "repository_url", "same_repository"]
