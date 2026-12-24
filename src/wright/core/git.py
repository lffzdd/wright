"""Git invocations for commands Wright runs outside the Shell sandbox.

A sandboxed command can write to a repository, so repository-local config and
hooks are untrusted input: ``core.fsmonitor``, filters and similar keys would
otherwise run code on the host. User and system config stay trusted.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

_FIXED_OVERRIDES = (
    "core.fsmonitor=false",
    f"core.hooksPath={os.devnull}",
    "protocol.ext.allow=never",
)
# Only these local keys keep their value. Everything else, including keys that
# are added to Git later, is neutralized, so this list must never name a key
# whose value Git executes.
_SAFE_LOCAL_KEY = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase"
    r"|precomposeunicode|symlinks|autocrlf|eol|safecrlf|abbrev|quotepath"
    r"|sparsecheckout|sparsecheckoutcone|untrackedcache|splitindex|worktree"
    r"|sharedrepository|commitgraph|multipackindex|preloadindex|fscache"
    r"|checkstat|trustctime)"
    r"|(branch|user|extensions|init|pack|index|feature|fetch|pull|push"
    r"|rebase|status|color|log|commit|tag)\..*"
    r"|remote\.[^=]*\.(url|pushurl|fetch|push|mirror|prune|tagopt)"
    r"|merge\.(ff|conflictstyle)|gc\.auto"
    # --includes lists the included keys on their own, and -c cannot unset these.
    r"|include\.path|includeif\..*",
    re.IGNORECASE,
)
_LOCAL_SCOPES = frozenset({"local", "worktree"})


def git_command(root: Path | str, *args: str, flags: tuple[str, ...] = ()) -> list[str]:
    """Build argv for running Git on the host against an untrusted repository."""
    overrides = (*_FIXED_OVERRIDES, *(f"{key}=" for key in _untrusted_local_keys(root)))
    return ["git", *flags, "-C", str(root), *(item for value in overrides for item in ("-c", value)), *args]


def remote_addresses(root: Path | str) -> dict[str, str]:
    """Every remote's address (its push address when it has one), without any sign-in it contains."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "config", "--local", "--no-includes", "-z", "--get-regexp", r"^remote\..*\.(url|pushurl)$"],
            capture_output=True, check=False, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    found: dict[str, dict[str, str]] = {}
    for entry in result.stdout.decode("utf-8", errors="replace").split("\0"):
        key, _, address = entry.partition("\n")
        name, _, kind = key.removeprefix("remote.").rpartition(".")
        if name and address:
            found.setdefault(name, {})[kind] = re.sub(r"//[^/@]*@", "//", address)
    return {name: item.get("pushurl") or item["url"] for name, item in found.items() if item.get("pushurl") or item.get("url")}


def _untrusted_local_keys(root: Path | str) -> tuple[str, ...]:
    # Listing config parses it without running any of it. On failure the real
    # command meets the same broken or missing repository and stops there.
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "config", "--includes", "--show-scope", "--name-only", "--list", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return ()
    if result.returncode != 0:
        return ()
    # With -z and --name-only, each entry is a scope and a name, NUL-separated.
    fields = result.stdout.decode("utf-8", errors="surrogateescape").replace("\t", "\0").split("\0")
    keys = dict.fromkeys(
        key for scope, key in zip(fields[::2], fields[1::2], strict=False)
        if scope in _LOCAL_SCOPES and not _SAFE_LOCAL_KEY.fullmatch(key)
    )
    return tuple(keys)



def git_dir(root: Path | str) -> Path | None:
    """The ``.git`` directory for ``root`` (a linked worktree's own one), or ``None``."""
    try:
        current = Path(root).expanduser().resolve()
    except OSError:
        return None
    for folder in (current, *current.parents):
        marker = folder / ".git"
        try:
            if marker.is_dir():
                return marker
            if marker.is_file():
                # A linked worktree or submodule: ".git" names the real directory.
                text = marker.read_text(encoding="utf-8").strip()
                if not text.startswith("gitdir:"):
                    return None
                return (folder / text[len("gitdir:"):].strip()).resolve()
        except (OSError, UnicodeDecodeError):
            return None
    return None


def outside_git_folder(root: Path) -> Path | None:
    """The Git folder of the checkout at ``root`` when it lies elsewhere, for commands that commit.

    That is the main repository of a linked worktree, the folder a submodule keeps in its
    parent, and the repository around a project that is one of its folders. A ``.git`` file
    is only believed when the folder it names points back: anyone who can write to the
    project can write that file.
    """
    home = Path.home()
    for folder in (root, *root.parents):
        # A home folder under version control says nothing about the projects in it.
        if folder != root and (folder == home or home.is_relative_to(folder)):
            return None
        marker = folder / ".git"
        try:
            if marker.is_symlink():
                return None
            if marker.is_dir():
                return marker if folder != root and (marker / "HEAD").is_file() else None
            if marker.is_file():
                return _pointing_back(marker)
        except (OSError, UnicodeDecodeError):
            return None
    return None


def _pointing_back(marker: Path) -> Path | None:
    own = git_dir(marker.parent)
    if own is None or not (own / "HEAD").is_file():
        return None
    if (own / "commondir").is_file():
        common = (own / (own / "commondir").read_text(encoding="utf-8").strip()).resolve()
        back = own / (own / "gitdir").read_text(encoding="utf-8").strip()
        return common if own.parent == common / "worktrees" and back.resolve() == marker.resolve() else None
    found = re.search(r"^\s*worktree\s*=\s*(.+?)\s*$", (own / "config").read_text(encoding="utf-8"), re.MULTILINE)
    return own if found is not None and (own / found[1].strip('"')).resolve() == marker.parent.resolve() else None


def head_branch(root: Path | str) -> str | None:
    """The branch checked out at ``root``, read from ``HEAD`` without running Git.

    ``None`` outside a checkout and on a detached ``HEAD``. Cheap enough for
    session lists, and runs nothing from the repository's config.
    """
    found = git_dir(root)
    if found is None:
        return None
    try:
        head = (found / "HEAD").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    prefix = "ref: refs/heads/"
    if not head.startswith(prefix):
        return None
    return head[len(prefix):] or None


_SWITCH = re.compile(r"^checkout: moving from (\S+) to (\S+)$")
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
# Parsed HEAD logs, keyed by path and checked against size and mtime.
_SWITCHES: dict[Path, tuple[tuple[int, int], list[tuple[float, str, str]]]] = {}


def _branch_switches(log: Path) -> list[tuple[float, str, str]]:
    """``(time, from, to)`` for every branch switch in a HEAD reflog, oldest first."""
    try:
        stat = log.stat()
    except OSError:
        return []
    key = (stat.st_size, stat.st_mtime_ns)
    cached = _SWITCHES.get(log)
    if cached and cached[0] == key:
        return cached[1]
    switches: list[tuple[float, str, str]] = []
    try:
        with log.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                head, _, message = line.rstrip("\n").partition("\t")
                found = _SWITCH.match(message)
                if not found:
                    continue
                # "<old> <new> <name> <email> <seconds> <zone>": the time follows the email.
                fields = head.rsplit(" ", 2)
                try:
                    switches.append((float(fields[1]), found.group(1), found.group(2)))
                except (IndexError, ValueError):
                    continue
    except OSError:
        return []
    _SWITCHES[log] = (key, switches)
    return switches


def branch_at(root: Path | str, when: float) -> str | None:
    """The branch that was checked out at ``root`` at ``when`` (a Unix time).

    Read from Git's own record of branch switches (``logs/HEAD``), without
    running Git. ``None`` when that branch was a detached commit or cannot be
    known; the current branch when the record shows no switches at all.
    """
    found = git_dir(root)
    if found is None:
        return None
    switches = _branch_switches(found / "logs" / "HEAD")
    if not switches:
        return head_branch(root)
    before = [to for at, _, to in switches if at <= when]
    name = before[-1] if before else switches[0][1]
    return None if _SHA.match(name) else name
