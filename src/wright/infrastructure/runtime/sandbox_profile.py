"""Shared immutable sandbox profile interpretation; no platform dispatch."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ...core.git import git_dir, outside_git_folder
from ...core.paths import wright_home
from ...core.temp_files import temp_base
from ...core.true_paths import alike, resolved
from ...domain.policy.permission.credentials import (
    SHELL_READS_OPENLY,
    credential_paths,
    credentials_in_home,
    is_env_file,
)
from ...domain.policy.permission.types import InvocationGrant
from .command_cache import command_home, place_link, put_settings


class SandboxUnavailable(RuntimeError):
    pass


def clean_environment() -> dict[str, str]:
    keys = {"PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL", "TZ",
            "TERM", "PYTHONIOENCODING", "VIRTUAL_ENV"}
    return {**{key: value for key, value in os.environ.items() if key in keys},
            "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


# What Wright wrote before; with more settings than these, the file is a command's own.
_ONLY_IDENTITY = re.compile(r"\[user\]\n(?:\t(?:name|email) = .*\n)*")


def trust_repositories(env: dict[str, str]) -> None:
    """Let Git work in folders of another account: a command does not run as the user who owns them.

    Git refuses that by itself, to keep another user's hooks from running. Here the
    sandbox decides what a command, and any hook it starts, can reach.
    """
    count = env.get("GIT_CONFIG_COUNT", "")
    index = int(count) if count.isdecimal() else 0
    env.update({
        f"GIT_CONFIG_KEY_{index}": "safe.directory", f"GIT_CONFIG_VALUE_{index}": "*",
        "GIT_CONFIG_COUNT": str(index + 1),
    })


def write_git_identity(home: Path, cwd: Path) -> None:
    """Give a sandboxed command's home the name and email for commits.

    Nothing else of the user's Git configuration goes along: it can hold
    credentials and name programs that Git would run.
    """
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "git" / "config"
    if "GIT_CONFIG_GLOBAL" not in os.environ and not (Path.home() / ".gitconfig").is_file() and not config.is_file():
        return
    git = shutil.which("git")
    if git is None:
        return
    try:
        # --includes also follows includeIf, for people with one identity per folder.
        found = subprocess.run(
            [git, "config", "--global", "--includes", "--null", "--get-regexp", r"^user\.(name|email)$"],
            cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False,
        ).stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return
    identity = dict(item.split("\n", 1) for item in found.split("\0") if "\n" in item)
    lines = [
        f'\t{key.removeprefix("user.")} = "{value}"'
        for key, value in identity.items()
        if value.isprintable() and not set(value) & {'"', "\\"}
    ]
    if lines:
        put_settings(home, ".gitconfig", "\n".join(["[user]", *lines, ""]), replaces=_ONLY_IDENTITY)


# Where version managers keep the Pythons and Nodes they install. Each holds
# installed programs only; their parents also hold credentials and settings.
_INTERPRETER_STORES = (
    ".local/share/uv/python", ".pyenv/versions", ".nvm/versions", ".local/share/fnm/node-versions",
    "Library/Application Support/fnm/node-versions", ".volta/tools/image", ".local/share/mise/installs",
    ".asdf/installs",
)


def interpreter_stores() -> tuple[Path, ...]:
    """Installed interpreters a project may use instead of the one that runs Wright.

    A fixed list: the project's own files, such as ``pyvenv.cfg``, name the
    interpreter too, but the agent can write them.
    """
    stores = (Path.home() / name for name in _INTERPRETER_STORES)
    return tuple(path for path in stores if path.is_dir() and not path.is_symlink())


def runtime_roots() -> tuple[Path, ...]:
    candidates = [Path(path) for path in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/System", "/Library/Frameworks", "/Library/Developer")]
    candidates.extend((Path(sys.base_prefix), Path(sys.executable).resolve().parent))
    for name in ("git", "node", "python3"):
        executable = shutil.which(name)
        if executable:
            resolved = Path(executable).resolve()
            candidates.append(resolved.parent)
            candidates.extend(_homebrew_roots(resolved))
    candidates.extend(_xcode_roots())
    candidates.extend(interpreter_stores())
    # Preserve /bin and /lib aliases: ELF interpreters use these literal paths.
    # Never infer read authority from arbitrary PATH directories.
    return tuple(dict.fromkeys(path.absolute() for path in candidates if path.is_dir()
                               and path.resolve() not in {Path.home().resolve(), Path(path.anchor)}))


def _homebrew_roots(executable: Path) -> tuple[Path, ...]:
    """Library trees a Homebrew tool loads from; never its var/ or etc/ state."""
    parts = executable.parts
    if "Cellar" not in parts:
        return ()
    prefix = Path(*parts[:parts.index("Cellar")])
    return tuple(prefix / name for name in ("Cellar", "opt", "lib", "bin", "sbin", "Frameworks", "share"))


def _xcode_roots() -> tuple[Path, ...]:
    """The active developer directory, which the /usr/bin tool shims load from."""
    link = Path("/var/db/xcode_select_link")
    return (link.resolve(),) if link.is_symlink() else ()


def profile_paths(grant: InvocationGrant) -> tuple[list[Path], list[Path]]:
    readable, writable = _granted_paths(grant)
    return readable, [*writable, *_outside_git_folders(grant, writable)]


def _granted_paths(grant: InvocationGrant) -> tuple[list[Path], list[Path]]:
    readable = [Path(path.value) for path in grant.shell_readable]
    writable = [Path(path.value) for path in grant.shell_writable]
    if not readable:
        readable = [Path(target.path.value) for target in grant.targets if target.operation == "file_read"]
    if not writable:
        writable = [Path(target.path.value) for target in grant.targets if target.operation == "file_write"]
    if not readable:
        raise SandboxUnavailable("Shell invocation has no authorized filesystem profile")
    return list(dict.fromkeys(readable)), list(dict.fromkeys(writable))


def _outside_git_folders(grant: InvocationGrant, writable: list[Path]) -> list[Path]:
    """Where a writable project's commits go when that is not inside the project."""
    origin = resolved(grant.origin or grant.cwd.value)
    folder = outside_git_folder(origin) if origin in writable else None
    if folder is None or _inside(folder, (*writable, resolved(wright_home()))):
        return []
    return [folder]


_GIT_CONTROL_NAMES = ("config", "config.worktree", "hooks")


def git_control_paths(grant: InvocationGrant) -> tuple[Path, ...]:
    """Repository files whose content decides what Git runs.

    Covers the repository gitdir and every submodule gitdir present at launch;
    a submodule initialised by the command itself is not matched again. In a linked
    worktree also the files that tie it to its repository.
    """
    _, writable = _granted_paths(grant)
    outside = _outside_git_folders(grant, writable)
    gitdirs = [gitdir for folder in (*(root / ".git" for root in writable), *outside) for gitdir in _gitdirs(folder)]
    paths = [gitdir / name for gitdir in gitdirs for name in _GIT_CONTROL_NAMES]
    if outside:
        origin = resolved(grant.origin or grant.cwd.value)
        own = git_dir(origin)
        paths += [origin / ".git"] if (origin / ".git").is_file() else []
        paths += [own / name for name in ("commondir", "gitdir", "config.worktree") if own is not None and own not in outside]
    return tuple(dict.fromkeys(paths))


def _gitdirs(gitdir: Path) -> list[Path]:
    if not gitdir.is_dir() or gitdir.is_symlink():
        return []
    found = [gitdir]
    pending = [gitdir / "modules"]
    while pending:
        current = pending.pop()
        if not current.is_dir() or current.is_symlink():
            continue
        if (current / "HEAD").is_file() and (current / "config").is_file():
            # A submodule gitdir; its own submodules sit in its modules/.
            found.append(current)
            pending.append(current / "modules")
            continue
        # Submodule names may contain slashes, so walk intermediate directories.
        pending.extend(child for child in current.iterdir() if child.is_dir())
    return found


def _inside(path: Path, places: Iterable[Path]) -> bool:
    return any(path == place or path.is_relative_to(place) for place in places)


@dataclass(frozen=True)
class ClosedPlaces:
    """What an otherwise readable computer keeps from one command.

    ``places`` are sign-ins, private keys and Wright's own folders. A folder or
    file the user authorized at or inside such a place is in ``opened`` and
    stays readable; a grant for a folder further up opens none of them.
    """

    places: tuple[Path, ...]
    opened: tuple[Path, ...]


def closed_places(grant: InvocationGrant) -> ClosedPlaces:
    home = Path.home()
    origin = resolved(grant.origin or grant.cwd.value)
    places = [resolved(wright_home()), resolved(temp_base())]
    for path in credential_paths(home, os.environ):
        real = resolved(path)
        # The project's own files stay readable: a key a variable names there, or a
        # dotfiles project the home folder links to. Not so the usual places when
        # the home folder itself is the project.
        if _inside(real, (origin,)) and not (path.is_relative_to(home) and real == resolved(home) / path.relative_to(home)):
            continue
        places.append(real)
    places = list(dict.fromkeys(places))
    readable, writable = profile_paths(grant)
    return ClosedPlaces(tuple(places), tuple(path for path in dict.fromkeys((*readable, *writable, *authorized_files(grant)))
                                             if _inside(path, places)))


# Devices and what the system tells about running programs, their environment included. A command sees its own,
# and on Linux also a /tmp of its own unless the shared one is open to the session.
_SYSTEM_VIEWS = tuple(Path(name) for name in (
    "/dev", "/proc", "/sys", "/run", "/private/var/run", *(("/tmp",) if sys.platform.startswith("linux") else ())))
_CLOSED_EVERY = 5.0


@lru_cache(maxsize=2)
def _closed_to_all(home: Path, _period: int) -> tuple[str, ...]:
    """Closed whatever is authorized. Kept for a moment, as a search asks for each of its files."""
    places = (*_SYSTEM_VIEWS, resolved(wright_home()), resolved(temp_base()),
              *(resolved(path) for path in credential_paths(home, os.environ)))
    return tuple(alike(f"{place}/") for place in places)


def commands_read(path: Path) -> bool:
    """Whether every sandboxed command can read this resolved path, without anything being authorized."""
    if not SHELL_READS_OPENLY or is_env_file(path.name):
        return False
    closed = _closed_to_all(Path.home(), int(time.monotonic() // _CLOSED_EVERY))
    return not alike(f"{path}/").startswith(closed)


def authorized_files(grant: InvocationGrant) -> tuple[Path, ...]:
    """Files the user authorized by name that are still the files they were."""
    paths = (Path(item.value) for item in grant.shell_files)
    return tuple(path for path in paths if path.is_file() and resolved(path) == path)


def authorized_credentials(grant: InvocationGrant) -> dict[str, Path]:
    """Credentials the user authorized, by where tools look for them in a home folder."""
    if not SHELL_READS_OPENLY:
        return {}
    opened = closed_places(grant).opened
    found = {}
    for name in credentials_in_home():
        real = resolved(Path.home() / name)
        for path in sorted(path for path in opened if _inside(path, (real,))):
            if path.exists():
                found[str(Path(name) / path.relative_to(real))] = path
    return found


def make_home(scratch: Path, cache: Path | None, grant: InvocationGrant, cwd: Path) -> Path:
    """The command's home folder with what the user's own offers it; in ``scratch`` when nothing is kept."""
    credentials = authorized_credentials(grant)
    home = (command_home(cache, credentials.values()) if cache is not None else None) or scratch
    write_git_identity(home, cwd)
    for name, path in credentials.items():
        place_link(home, cache, name, path)
    return home


# Bubblewrap hides files, not names, so ``.env`` files have to be found first.
_ENV_SEARCH_DEPTH, _ENV_SEARCH_SECONDS, _ENV_SEARCH_EVERY = 5, 1.0, 300
_ENV_SEARCH_SKIPS = frozenset({"node_modules", "site-packages", "venv", "target", "dist", "build", "__pycache__", "Library"})


def env_files(grant: InvocationGrant) -> tuple[Path, ...]:
    """``.env`` files in the home folder and beside the project that the user has not authorized.

    Best effort: the search is bounded in depth and time, and repeated every five minutes.
    """
    readable, _ = profile_paths(grant)
    around = {resolved(Path.home()), *(root.parent for root in readable if len(root.parent.parts) > 2)}
    outermost = sorted(root for root in around if not _inside(root, around - {root}))
    found = _find_env_files(tuple(outermost), int(time.monotonic() // _ENV_SEARCH_EVERY))
    # A file deleted since the search has nothing to cover, and covering it would fail the command.
    return tuple(path for path in found if path.is_file() and not _inside(path, (*readable, *authorized_files(grant))))


@lru_cache(maxsize=8)
def _find_env_files(roots: tuple[Path, ...], _period: int) -> tuple[Path, ...]:
    end = time.monotonic() + _ENV_SEARCH_SECONDS
    found: list[Path] = []
    level = [str(root) for root in roots]
    for _ in range(_ENV_SEARCH_DEPTH):
        below: list[str] = []
        for folder in level:
            if time.monotonic() > end:
                return tuple(found)
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if is_env_file(entry.name) and entry.is_file(follow_symlinks=False):
                            found.append(Path(entry.path))
                        elif (not entry.name.startswith(".") and entry.name not in _ENV_SEARCH_SKIPS
                              and entry.is_dir(follow_symlinks=False)):
                            below.append(entry.path)
            except OSError:
                continue
        level = below
    return tuple(found)


def tool_environment() -> dict[str, str]:
    """Point toolchains at what is installed already; a command's own home folder has none of it."""
    home, env = Path.home(), {}
    rustup = Path(os.environ.get("RUSTUP_HOME") or home / ".rustup")
    if rustup.is_dir():
        env["RUSTUP_HOME"] = str(rustup)
    modules = Path(os.environ.get("GOMODCACHE") or Path(os.environ.get("GOPATH") or home / "go") / "pkg" / "mod")
    downloads = modules / "cache" / "download"
    if downloads.is_dir():
        # A module proxy made of files: what was downloaded before needs no network.
        env["GOPROXY"] = ",".join((downloads.as_uri(), os.environ.get("GOPROXY") or "https://proxy.golang.org,direct"))
    return env


def ancestors_within(path: Path, roots: list[Path]) -> tuple[Path, ...]:
    """Directories whose rename would move ``path`` out from under a path rule."""
    return tuple(parent for parent in (path, *path.parents)
                 if any(parent == root or parent.is_relative_to(root) for root in roots))


