"""Downloads that a project's sandboxed commands keep for the next one.

Every sandboxed command has a home folder of its own that ends with it, so npm,
uv and the like would fetch everything again each time. The folders in which
such tools keep downloads lead to one folder per project instead. Projects do
not share it: whatever a command leaves there may be run by later ones.

Commands can write to that folder, so nothing in it can be trusted to be what
Wright put there. Wright itself only goes into it through ``_folder``, which
follows no links.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ...core.paths import project_id, wright_home
from ...domain.policy.permission.credentials import SHELL_READS_OPENLY

_UNUSED_SECONDS = 30 * 24 * 3600
_FOLDER_FLAGS = getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)

# Folder in a command's home -> its name in the project's cache. Only folders of
# downloads and what is built from them, not settings.
_KEPT = {
    ".cache": "cache", ".npm": "npm", ".cargo": "cargo", "go/pkg": "go", ".local/share/uv": "uv",
    ".bun/install/cache": "bun", ".local/share/pnpm": "pnpm", ".yarn/berry": "yarn", ".m2/repository": "maven",
    ".gradle/caches": "gradle", ".gradle/wrapper": "gradle-wrapper", ".nuget/packages": "nuget",
    ".pub-cache": "pub", ".local/share/gem": "gem",
    **({"Library/Caches": "library-caches", "Library/pnpm": "pnpm"} if sys.platform == "darwin" else {}),
}

_prune_once = threading.Lock()
_pruned = False


def caches_dir() -> Path:
    return wright_home() / "caches"


def project_cache(project: Path) -> Path | None:
    """The project's folder, created when missing; None when there cannot be one."""
    if not SHELL_READS_OPENLY:
        return None
    path = caches_dir() / project_id(project)
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return None
        # When it was used last, for ``prune``.
        os.utime(path)
    except OSError:
        return None
    _prune_in_background()
    return path


def link_into_home(home: Path, cache: Path) -> None:
    """Make the folders of downloads in a command's new home lead to the project's cache."""
    for name, kept in _KEPT.items():
        try:
            with _folder(cache, (kept,)):
                pass
        except OSError:
            # A command put something else there; this folder is not kept then.
            continue
        link = home / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(cache / kept, target_is_directory=True)


def place_link(home: Path, cache: Path | None, name: str, target: Path) -> None:
    """Put a link to ``target`` at ``name`` of a command's home, unless something is there."""
    root, parts = home, Path(name).parts
    for folder, kept in _KEPT.items() if cache is not None else ():
        inside = Path(folder).parts
        if len(parts) > len(inside) and parts[:len(inside)] == inside:
            root, parts = cache, (kept, *parts[len(inside):])
    try:
        with _folder(root, parts[:-1]) as folder:
            _replace_link(folder, parts[-1], target)
    except OSError:
        # A command left something else where the folder should be.
        return


def add_installed(cache: Path, *, rust: bool) -> None:
    """Offer what the user's own tools downloaded before, without letting commands change it."""
    home = Path.home()
    cargo = Path(os.environ.get("CARGO_HOME") or home / ".cargo")
    try:
        for name in ("config.toml", "config"):
            if (cargo / name).is_file():
                with _folder(cache, ("cargo",)) as folder:
                    _replace_link(folder, name, cargo / name)
        for registry in _folders(cargo / "registry" / "cache") if rust else ():
            _add_registry(cache, cargo / "registry", registry.name)
        with _folder(cache, ("uv", "python")) as folder:
            for python in _folders(home / ".local/share/uv/python"):
                if not python.name.startswith("."):
                    _replace_link(folder, python.name, python)
    except OSError:
        # Only a head start: without it the tools download what they need.
        return


def _add_registry(cache: Path, registry: Path, name: str) -> None:
    """Cargo's archives are linked; its index is copied, because Cargo updates it in place."""
    archives = registry / "cache" / name
    changed = str(archives.stat().st_mtime_ns)
    with _folder(cache, ("cargo", "registry", "cache", name)) as folder:
        with _folder(cache, ("added",)) as added:
            if _read_link(added, name) == changed:
                return
        for entry in os.listdir(folder):
            # Cargo cannot replace an archive whose link leads nowhere.
            if (target := _read_link(folder, entry)) and target.startswith(str(archives)) and not os.path.exists(target):
                os.unlink(entry, dir_fd=folder)
        for archive in os.listdir(archives):
            if archive.endswith(".crate"):
                _add_link(folder, archive, archives / archive)
    index = registry / "index" / name
    for current, _, files in os.walk(index / ".cache"):
        below = Path(current).relative_to(index).parts
        with _folder(cache, ("cargo", "registry", "index", name, *below)) as folder:
            for file in files:
                _copy_newer(Path(current) / file, folder, file)
    if (index / "config.json").is_file():
        with _folder(cache, ("cargo", "registry", "index", name)) as folder:
            _copy_newer(index / "config.json", folder, "config.json")
    # Last, so an interrupted run is repeated.
    with _folder(cache, ("added",)) as added:
        _replace_link(added, name, Path(changed))


def _folders(path: Path) -> list[Path]:
    try:
        return [entry for entry in path.iterdir() if entry.is_dir() and not entry.is_symlink()]
    except OSError:
        return []


@contextmanager
def _folder(root: Path, parts: tuple[str, ...]) -> Iterator[int]:
    """A descriptor of a folder below ``root``, made when missing. A link on the way is an error."""
    current = os.open(root, os.O_RDONLY | _FOLDER_FLAGS)
    try:
        for part in parts:
            try:
                os.mkdir(part, mode=0o700, dir_fd=current)
            except FileExistsError:
                pass
            below = os.open(part, os.O_RDONLY | _FOLDER_FLAGS, dir_fd=current)
            os.close(current)
            current = below
        yield current
    finally:
        os.close(current)


def _read_link(folder: int, name: str) -> str:
    try:
        return os.readlink(name, dir_fd=folder)
    except OSError:
        return ""


def _add_link(folder: int, name: str, target: Path) -> None:
    try:
        os.symlink(target, name, dir_fd=folder)
    except FileExistsError:
        pass


def _replace_link(folder: int, name: str, target: Path) -> None:
    """A link that leads elsewhere is replaced; a file a tool wrote there stays."""
    found = _read_link(folder, name)
    if found and found != str(target):
        os.unlink(name, dir_fd=folder)
    _add_link(folder, name, target)


def _copy_newer(source: Path, folder: int, name: str) -> None:
    info = source.stat()
    try:
        there = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if there.st_mtime >= info.st_mtime or stat.S_ISDIR(there.st_mode):
            return
        os.unlink(name, dir_fd=folder)
    except FileNotFoundError:
        pass
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
    with os.fdopen(descriptor, "wb") as copy, source.open("rb") as original:
        shutil.copyfileobj(original, copy)


def _prune_in_background() -> None:
    global _pruned
    with _prune_once:
        if _pruned:
            return
        _pruned = True
    threading.Thread(target=prune, name="wright-cache-prune", daemon=True).start()


def prune() -> None:
    """Remove the caches of projects that nobody worked in for a month."""
    limit = time.time() - _UNUSED_SECONDS
    try:
        entries = list(caches_dir().iterdir())
    except OSError:
        return
    for path in entries:
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISDIR(info.st_mode) and info.st_mtime < limit:
            shutil.rmtree(path, onerror=_retry_writable)


def _retry_writable(remove, path, _error) -> None:
    # Go makes the folders of its modules read-only.
    try:
        os.chmod(Path(path).parent, 0o700)
        remove(path)
    except (OSError, TypeError):
        return


__all__ = ["add_installed", "caches_dir", "link_into_home", "place_link", "project_cache", "prune"]
