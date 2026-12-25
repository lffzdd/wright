"""The home folder and the downloads that a project's sandboxed commands keep for the next one.

Sandboxed commands do not get the user's home folder. Theirs has the same path
every time, because tools write down where they keep things: compilers in their
module caches, pnpm in ``node_modules``, uv in the links of an environment. The
folders for downloads lead to folders of their own, so that they can be emptied
one by one. Projects share none of it: whatever a command leaves there may be
run by later ones.

Commands can write to that folder, so nothing in it can be trusted to be what
Wright put there. Wright itself only goes into it through ``_folder``, which
follows no links.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ...core.paths import project_id, wright_home
from ...core.remove_tree import remove_tree
from ...domain.policy.permission.credentials import SHELL_READS_OPENLY
from .npm_packages import CONTENT, archives_for, uses_npm
from .project_folders import folders_of
from .uv_packages import clone, packages_for, user_cache, uses_uv

_UNUSED_SECONDS = 30 * 24 * 3600
_RECENT_SECONDS = 24 * 3600
_PRUNE_EVERY = 6 * 3600
_REMOVING = ".removing-"
_ADDED = "added"
_HOME = "home"
# Less than this in a home folder is not worth taking it from a command that runs.
_SMALL_HOME = 50 * 1024**2
_FOLDERS_BY_DESCRIPTOR = os.open in os.supports_dir_fd
_FOLDER_FLAGS = getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)

# Folder in a command's home -> its name in the project's cache. Only folders of
# downloads and what is built from them, not settings.
_KEPT = {
    ".cache": "cache", ".npm": "npm", ".cargo": "cargo", "go/pkg": "go", ".local/share/uv": "uv", ".rustup": "rustup",
    ".bun/install/cache": "bun", ".local/share/pnpm": "pnpm", ".yarn/berry": "yarn", ".m2/repository": "maven",
    ".gradle/caches": "gradle", ".gradle/wrapper": "gradle-wrapper", ".nuget/packages": "nuget",
    ".pub-cache": "pub", ".local/share/gem": "gem",
    **({"Library/Caches": "library-caches", "Library/pnpm": "pnpm"} if sys.platform == "darwin" else {}),
}

_prune_lock = threading.Lock()
_next_prune = 0.0


def caches_dir() -> Path:
    return wright_home() / "caches"


def project_cache(project: Path, *, limit_gb: int = 0) -> Path | None:
    """The project's folder, created when missing; None when there cannot be one.

    ``limit_gb`` is how much the folders of all projects may take, 0 for any amount.
    """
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
    _prune_in_background(limit_gb)
    return path


def command_home(cache: Path, credentials: Iterable[Path] = ()) -> Path | None:
    """The home folder of the project's commands; None when a command put something else there.

    Commands that may read some of the user's credentials have another one: it
    has links to them, over which every other command would stumble.
    """
    names = sorted(str(path) for path in credentials)
    name = f"{_HOME}-{sha256(chr(0).join(names).encode()).hexdigest()[:8]}" if names else _HOME
    try:
        with _folder(cache, (name,)):
            pass
    except OSError:
        return None
    _link_downloads(cache / name, cache)
    return cache / name


def put_settings(home: Path, name: str, text: str, *, replaces: re.Pattern[str]) -> None:
    """Write a small file in a command's home, unless a command has made it something else than ``replaces``."""
    if not _FOLDERS_BY_DESCRIPTOR:
        (home / name).write_text(text, encoding="utf-8")  # the home is new there
        return
    try:
        with _folder(home, ()) as folder:
            try:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
            except FileNotFoundError:
                pass
            else:
                with os.fdopen(descriptor, "rb") as file:
                    found = file.read(10_000).decode("utf-8", errors="replace")
                if found == text or not replaces.fullmatch(found):
                    return
            new = f".{name}-{uuid4().hex}"
            descriptor = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=folder)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(text)
            os.replace(new, name, src_dir_fd=folder, dst_dir_fd=folder)
    except OSError:
        # A command left a link or a folder in its place.
        return


def _link_downloads(home: Path, cache: Path) -> None:
    for name, kept in _KEPT.items():
        try:
            with _folder(cache, (kept,)):
                pass
            *parents, last = Path(name).parts
            with _folder(home, tuple(parents)) as folder:
                _replace_link(folder, last, cache / kept)
        except OSError:
            # A command put something else there; this folder is not kept then.
            continue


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


def add_packages(cache: Path, command: str, folders: Iterable[Path]) -> None:
    """Offer what the user's package managers have for what ``command`` may install in ``folders``."""
    folders = folders_of(command, folders)
    for uses, add in ((uses_uv, _add_wheels), (uses_npm, _add_npm_archives)):
        if uses(command):
            try:
                add(cache, command, folders)
            except (OSError, ValueError):
                # Only a head start, as below.
                continue


def _add_wheels(cache: Path, command: str, folders: tuple[Path, ...]) -> None:
    user = user_cache()
    for package, wheels in packages_for(command, folders, user).items():
        for name, unpacked in wheels.items():
            with _folder(cache, ("cache", "uv", unpacked.parent.name)) as folder:
                if unpacked.name not in os.listdir(folder):
                    clone(unpacked, folder, unpacked.name)
            with _folder(cache, ("cache", "uv", *package.relative_to(user).parts)) as folder:
                for said in package.glob(f"{name}.*"):
                    if said.suffix != ".lock":
                        _copy_newer(said, folder, said.name)
                _add_link(folder, name, Path(os.readlink(package / name)))
        for index in user.glob(f"simple-v*/pypi/{package.name}.rkyv"):
            with _folder(cache, ("cache", "uv", *index.parent.relative_to(user).parts)) as folder:
                _copy_newer(index, folder, index.name)


def _add_npm_archives(cache: Path, _command: str, folders: tuple[Path, ...]) -> None:
    for parts, archive in archives_for(folders):
        if not os.path.lexists(cache.joinpath("npm", *CONTENT, *parts)):
            with _folder(cache, ("npm", *CONTENT, *parts[:-1])) as folder:
                _copy_newer(archive, folder, parts[-1])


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
            versions = home / ".local/share/uv/python"
            installed = [python for python in _folders(versions) if not python.name.startswith(".")]
            _drop_pythons(folder, versions, {python.name for python in installed})
        for python in installed:
            # uv takes only a real folder for an installation. For a link it would download
            # the version again and write through the link into the user's own.
            with _folder(cache, ("uv", "python", python.name)) as folder:
                for part in python.iterdir():
                    _replace_link(folder, part.name, part)
        _add_toolchains(cache, Path(os.environ.get("RUSTUP_HOME") or home / ".rustup"))
    except OSError:
        # Only a head start: without it the tools download what they need.
        return


def _add_toolchains(cache: Path, rustup: Path) -> None:
    """The user's Rust toolchains, in a folder where rustup can install the version a project names."""
    toolchains = rustup / "toolchains"
    with _folder(cache, ("rustup", "toolchains")) as folder:
        for name in os.listdir(folder):
            if (target := _read_link(folder, name)).startswith(str(toolchains)) and not os.path.exists(target):
                os.unlink(name, dir_fd=folder)
        for toolchain in _folders(toolchains):
            _replace_link(folder, toolchain.name, toolchain)
    if (rustup / "settings.toml").is_file():  # which one is the default
        with _folder(cache, ("rustup",)) as folder:
            _copy_newer(rustup / "settings.toml", folder, "settings.toml")


def _drop_pythons(folder: int, versions: Path, installed: set[str]) -> None:
    """Remove links to a whole version, and versions the user no longer has."""
    for name in os.listdir(folder):
        if _read_link(folder, name).startswith(str(versions)):
            os.unlink(name, dir_fd=folder)
        elif name not in installed:
            try:
                below = os.open(name, os.O_RDONLY | _FOLDER_FLAGS, dir_fd=folder)
            except OSError:
                continue
            try:
                parts = os.listdir(below)
                if not parts or not all(_read_link(below, part).startswith(str(versions)) for part in parts):
                    continue  # a command installed it here
                for part in parts:
                    os.unlink(part, dir_fd=below)
            finally:
                os.close(below)
            os.rmdir(name, dir_fd=folder)


def _add_registry(cache: Path, registry: Path, name: str) -> None:
    """Cargo's archives are linked; its index is copied, because Cargo updates it in place."""
    archives = registry / "cache" / name
    changed = str(archives.stat().st_mtime_ns)
    with _folder(cache, ("cargo", "registry", "cache", name)) as folder:
        with _folder(cache, (_ADDED,)) as added:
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
    with _folder(cache, (_ADDED,)) as added:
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


def _prune_in_background(limit_gb: int) -> None:
    global _next_prune
    with _prune_lock:
        now = time.monotonic()
        if now < _next_prune:
            return
        _next_prune = now + _PRUNE_EVERY
    threading.Thread(target=prune, args=(limit_gb,), name="wright-cache-prune", daemon=True).start()


def prune(limit_gb: int = 0) -> None:
    """Remove what nobody used for a month, then what was used longest ago until the rest fits.

    ``limit_gb`` is for all projects together; 0 sets none. What the last day
    brought stays in any case: a command may be working with it.
    """
    now = time.time()
    caches: dict[Path, float] = {}
    try:
        entries = list(caches_dir().iterdir())
    except OSError:
        return
    for path in entries:
        try:
            info = path.lstat()
        except OSError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            continue
        if path.name.startswith(_REMOVING):
            remove_tree(path)  # Wright ended before it was done
        elif info.st_mtime < now - _UNUSED_SECONDS:
            _remove(path)
        else:
            caches[path] = info.st_mtime
    if limit_gb > 0:
        _shrink(caches, limit_gb * 1024**3, now - _RECENT_SECONDS)


def _shrink(caches: dict[Path, float], limit: int, recent: float) -> None:
    # Per project and tool: how much there is, and when the last of it came.
    parts = {(cache, name): _measure(cache / name) for cache in caches for name in _names(cache)}
    total = sum(size for size, _ in parts.values())
    # Projects at rest go first and whole, the one used longest ago before the others.
    for cache in sorted(caches, key=lambda path: caches[path]):
        if total <= limit or caches[cache] >= recent:
            break
        _remove(cache)
        for key in [key for key in parts if key[0] == cache]:
            total -= parts.pop(key)[0]
    # Then, in projects in use, the tools that downloaded nothing for longest.
    for (cache, name), (size, changed) in sorted(parts.items(), key=lambda item: item[1][1]):
        if total <= limit or changed >= recent:
            break
        if name == _ADDED or size <= (_SMALL_HOME if name.startswith(_HOME) else 0):
            continue
        _remove(cache / name)
        if name == "cargo":
            # It says which of the user's crates are linked there already.
            _remove(cache / _ADDED)
        total -= size


def _names(cache: Path) -> list[str]:
    try:
        return os.listdir(cache)
    except OSError:
        return []


def _measure(path: Path) -> tuple[int, float]:
    """The space a folder takes on the disk and when something in it was last written."""
    size, changed = 0, 0.0
    seen: set[int] = set()
    waiting = [str(path)]
    while waiting:
        folder = waiting.pop()
        try:
            if stat.S_ISLNK(os.lstat(folder).st_mode):
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        waiting.append(entry.path)
                    else:
                        if info.st_nlink > 1:
                            if info.st_ino in seen:
                                continue
                            seen.add(info.st_ino)
                        size += info.st_blocks * 512
                    # Unpacked files keep the date they were made, so the date of the entry counts.
                    changed = max(changed, info.st_ctime)
        except OSError:
            continue
        time.sleep(0)  # the interface shares the interpreter with this thread
    return size, changed


def _remove(path: Path) -> None:
    """Take a folder out of the reach of commands in one step, then delete it."""
    away = caches_dir() / f"{_REMOVING}{uuid4().hex}"
    try:
        os.rename(path, away)
    except OSError:
        return
    remove_tree(away)


__all__ = ["add_installed", "add_packages", "caches_dir", "command_home", "place_link", "project_cache", "prune", "put_settings"]
