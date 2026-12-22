"""Shared immutable sandbox profile interpretation; no platform dispatch."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ...domain.policy.permission.types import InvocationGrant


class SandboxUnavailable(RuntimeError):
    pass


def clean_environment() -> dict[str, str]:
    keys = {"PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL", "TZ",
            "TERM", "PYTHONIOENCODING", "VIRTUAL_ENV"}
    return {**{key: value for key, value in os.environ.items() if key in keys},
            "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def write_git_identity(home: Path, cwd: Path) -> None:
    """Give a sandboxed command's temporary home the name and email for commits.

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
        (home / ".gitconfig").write_text("\n".join(["[user]", *lines, ""]), encoding="utf-8")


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
    readable = [Path(path.value) for path in grant.shell_readable]
    writable = [Path(path.value) for path in grant.shell_writable]
    if not readable:
        readable = [Path(target.path.value) for target in grant.targets if target.operation == "file_read"]
    if not writable:
        writable = [Path(target.path.value) for target in grant.targets if target.operation == "file_write"]
    if not readable:
        raise SandboxUnavailable("Shell invocation has no authorized filesystem profile")
    return list(dict.fromkeys(readable)), list(dict.fromkeys(writable))


_GIT_CONTROL_NAMES = ("config", "config.worktree", "hooks")


def git_control_paths(grant: InvocationGrant) -> tuple[Path, ...]:
    """Repository files whose content decides what Git runs.

    Covers the repository gitdir and every submodule gitdir present at launch;
    a submodule initialised by the command itself is not matched again.
    """
    _, writable = profile_paths(grant)
    gitdirs = [gitdir for root in writable for gitdir in _gitdirs(root / ".git")]
    return tuple(dict.fromkeys(gitdir / name for gitdir in gitdirs for name in _GIT_CONTROL_NAMES))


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


def ancestors_within(path: Path, roots: list[Path]) -> tuple[Path, ...]:
    """Directories whose rename would move ``path`` out from under a path rule."""
    return tuple(parent for parent in (path, *path.parents)
                 if any(parent == root or parent.is_relative_to(root) for root in roots))


